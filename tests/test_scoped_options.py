"""从账号快照到真实运行计划，覆盖重复任务、冲突和跨账号隔离。"""

import json

import pytest
from maafw_interface.host.option_secrets import DPAPI_SECRET_OPENER, open_task_snapshot
from maafw_interface.interface.models import MaaFWInterface
from maafw_interface.interface.password_values import snapshot_sealed_values
from maafw_interface.interface.task_config import normalize_task_options_by_task
from maafw_interface.runner.run_plan import build_maafw_run_plan

from maafw_adapter import scoped_options as scopes
from maafw_adapter.shell_instances import ShellInstance, ShellTask, plan_instance_import


@pytest.fixture
def interface():
    return MaaFWInterface.model_validate(
        {
            "interface_version": 2,
            "name": "Example",
            "controller": [
                {"name": "PC", "type": "Win32", "option": ["Delay"]},
                {"name": "Android", "type": "Adb"},
            ],
            "resource": [
                {"name": "A", "path": ["."], "option": ["Login"]},
                {"name": "B", "path": ["."], "option": ["Login"]},
                {"name": "C", "path": ["."]},
            ],
            "task": [
                {"name": "Start", "entry": "Start"},
                {"name": "Daily", "entry": "Daily"},
                {"name": "Custom", "entry": "Custom", "option": ["Delay"]},
            ],
            "option": {
                "Login": {
                    "type": "input",
                    "inputs": [{"name": "token", "secret": True}],
                    "pipeline_override": {"Auth": {"attach": {"token": "{token}"}}},
                },
                "Delay": {
                    "type": "input",
                    "inputs": [{"name": "ms", "default": "10", "pipeline_type": "int"}],
                    "pipeline_override": {"Click": {"post_delay": "{ms}"}},
                },
            },
        }
    )


def legacy():
    order = ["Start", "Daily", "Daily__MAS_DUP__2", "Custom"]
    return {
        "taskOrder": order,
        "taskChecked": dict.fromkeys(order, True),
        "taskOptions": {
            "Start": {"Login": {"token": "demo"}},
            "Daily": {"Login": {"token": ""}},
            "Custom": {"Delay": {"ms": "90"}},
        },
        "controllerOptions": {"Delay": {"ms": "0"}},
    }


@pytest.mark.parametrize("resource", ["A", "B"])
def test_shared_input_reaches_all_runs_and_preserves_task_override(
    tmp_path, interface, resource
):
    raw = legacy()
    original = scopes.expand_options(raw, interface, None, resource)
    assert original["taskOptions"]["Daily"]["Login"]["token"] == ""
    assert "Login" not in original["taskOptions"]["Custom"]
    confirmed = scopes.split_options(
        {**raw, "resourceOptions": {"Login": {"token": "demo"}}}, interface
    )
    expanded = scopes.expand_options(confirmed, interface, None, resource)
    plan = build_maafw_run_plan(
        tmp_path,
        interface,
        controller_name="PC",
        resource_name=resource,
        task_snapshot=expanded,
    )
    assert [
        task.pipelineOverride["Auth"]["attach"]["token"] for task in plan.tasks
    ] == ["demo"] * 4
    assert [task.pipelineOverride["Click"]["post_delay"] for task in plan.tasks] == [
        0,
        0,
        0,
        90,
    ]
    assert raw == legacy()
    inactive = scopes.expand_options(confirmed, interface, "Android", "C")
    assert not inactive["taskOptions"]["Daily"]
    assert scopes.expand_options(raw, interface, "Android", "C") == raw


@pytest.mark.parametrize("source", ["MXU", "MFW-PyQt6"])
def test_shell_shared_values_use_only_recorded_fields(tmp_path, interface, source):
    def task(name, ms):
        value = {"ms": ms}
        if source == "MXU":
            value = {"type": "input", "values": value}
        return ShellTask(name, raw_options={"Delay": value})

    instance = ShellInstance(
        "1",
        "example",
        source,
        tasks=[task("Start", "50"), ShellTask("Daily"), task("Custom", "90")],
    )
    plan = plan_instance_import(instance, interface)
    assert plan.snapshot["controllerOptions"] == {"Delay": {"ms": "50"}}
    assert not plan.shared_conflicts
    run = build_maafw_run_plan(
        tmp_path,
        interface,
        controller_name="PC",
        resource_name="C",
        task_snapshot=scopes.expand_options(plan.snapshot, interface, "PC", "C"),
    )
    assert [task.pipelineOverride["Click"]["post_delay"] for task in run.tasks] == [
        50,
        50,
        90,
    ]
    instance.tasks[1] = task("Start", "20")
    pending = plan_instance_import(instance, interface)
    assert pending.shared_conflicts == {"Delay"}
    assert "controllerOptions" not in pending.snapshot
    assert [v["Delay"]["ms"] for v in pending.snapshot["taskOptions"].values()] == [
        "50",
        "20",
        "90",
    ]
    instance.tasks = [ShellTask("Start"), task("Custom", "90")]
    assert "controllerOptions" not in plan_instance_import(instance, interface).snapshot

    # 同名任务只有显式写入的那一份应保留覆盖，另一份应继续跟随账号。
    instance.global_options = task("Start", "50").raw_options
    instance.tasks = [ShellTask("Custom"), task("Custom", "50")]
    imported = plan_instance_import(instance, interface).snapshot
    assert imported["controllerOptions"]["Delay"] == {"ms": "50"}
    assert "Delay" not in imported["taskOptions"]["Custom"]
    imported["controllerOptions"]["Delay"] = {"ms": "0"}
    run = build_maafw_run_plan(
        tmp_path,
        interface,
        controller_name="PC",
        resource_name="C",
        task_snapshot=scopes.expand_options(imported, interface, "PC", "C"),
    )
    assert [t.pipelineOverride["Click"]["post_delay"] for t in run.tasks] == [0, 50]
    instance.tasks = [ShellTask("Start"), task("Daily", "70")]
    pending = plan_instance_import(instance, interface)
    assert pending.shared_conflicts == {"Delay"}
    assert pending.snapshot["taskOptions"]["Start"]["Delay"] == {"ms": "50"}
    assert pending.snapshot["taskOptions"]["Daily"]["Delay"] == {"ms": "70"}

    # 明确存了空字符串表示回到项目默认，和外壳没记录此字段不同。
    instance.global_options = {}
    instance.tasks = [task("Daily", "")]
    blank = plan_instance_import(instance, interface).snapshot
    assert blank["controllerOptions"]["Delay"] == {"ms": ""}
    run = build_maafw_run_plan(
        tmp_path,
        interface,
        controller_name="PC",
        resource_name="C",
        task_snapshot=scopes.expand_options(blank, interface, "PC", "C"),
    )
    assert run.tasks[0].pipelineOverride["Click"]["post_delay"] == 10


@pytest.mark.parametrize("queued", [False, True])
def test_import_resource_does_not_create_controller_override(
    tmp_path, interface, queued
):
    interface.resource[0].option.append("Delay")
    instance = ShellInstance(
        "1",
        "example",
        "MFAAvalonia",
        resource="A",
        resource_options={"A": [{"name": "Delay", "data": {"ms": "50"}}]},
        tasks=[ShellTask("Daily")] if queued else [],
    )
    imported = plan_instance_import(instance, interface).snapshot
    assert imported["resourceOptions"] == {"Delay": {"ms": "50"}}
    assert "controllerOptions" not in imported
    if queued:
        imported["resourceOptions"]["Delay"] = {"ms": "20"}
        run = build_maafw_run_plan(
            tmp_path,
            interface,
            controller_name="PC",
            resource_name="A",
            task_snapshot=scopes.expand_options(imported, interface, "PC", "A"),
        )
        assert run.tasks[0].pipelineOverride["Click"]["post_delay"] == 20


def test_conflict_keeps_originals_until_confirmed_and_never_enters_templates(interface):
    raw = legacy()
    raw["taskOptions"]["Daily"]["Login"]["token"] = "different"
    raw["taskOrder"].append("__MXU_PRETASK__before")
    raw["taskOptions"]["__MXU_PRETASK__before"] = {"Delay": {"ms": "10"}}
    stored = scopes.split_options(raw, interface)
    assert stored["taskOptions"] == raw["taskOptions"]
    assert "resourceOptions" not in stored
    shared = scopes.queue_only(stored, interface)
    assert "controllerOptions" not in shared
    assert not shared["taskOptions"]["Start"]
    assert not shared["taskOptions"]["Daily"]
    assert shared["taskOptions"]["Custom"] == {"Delay": {"ms": "90"}}
    hidden = {
        **stored,
        "taskOrder": ["Daily"],
        "pendingSharedTaskIds": ["Start"],
    }
    assert (
        scopes.split_options(hidden, interface)["taskOptions"]["Start"]
        == raw["taskOptions"]["Start"]
    )
    exported = scopes.queue_only(hidden, interface)
    assert "pendingSharedTaskIds" not in exported
    assert "Start" not in exported["taskOptions"]
    hidden["resourceOptions"] = {"Login": {"token": "chosen"}}
    confirmed = scopes.split_options(hidden, interface)
    assert "pendingSharedTaskIds" not in confirmed
    assert "Start" not in confirmed["taskOptions"]
    stored["resourceOptions"] = {"Login": {"token": "chosen"}}
    expanded = scopes.expand_options(stored, interface, "PC", "A")
    assert expanded["taskOptions"]["Daily"]["Login"] == {"token": "chosen"}
    assert expanded["taskOptions"]["__MXU_PRETASK__before"] == {"Delay": {"ms": "10"}}


def test_new_queue_defaults_are_not_legacy_choices(tmp_path, interface, monkeypatch):
    monkeypatch.setattr(scopes, "view_dir", lambda _: tmp_path)
    monkeypatch.setattr(scopes, "load_interface_model_cached", lambda _: interface)
    order = ["Start", "Daily"]
    defaults = normalize_task_options_by_task({}, order, interface)
    raw = json.dumps({"taskOrder": order, "taskOptions": defaults})
    new = json.loads(scopes.prepare_snapshot("script", raw, previous="{}"))
    assert new["taskOptions"] == {"Start": {}, "Daily": {}}
    existing = json.loads(scopes.prepare_snapshot("script", raw, previous=raw))
    assert existing["taskOptions"] == defaults


def test_missing_legacy_source_does_not_promote_remaining_value(interface):
    raw = {
        "taskOrder": ["Daily"],
        "pendingSharedTaskIds": ["Removed"],
        "taskOptions": {
            "Removed": {"Delay": {"ms": "10"}},
            "Daily": {"Delay": {"ms": "20"}},
        },
    }
    pending = set()
    assert scopes.split_options(raw, interface, conflicts=pending) == raw
    assert pending == {"Delay"}
    assert scopes.expand_options(raw, interface, "PC", "A") == raw
    raw["controllerOptions"] = {"Delay": {"ms": "10"}}
    confirmed = scopes.split_options(raw, interface)
    assert confirmed["taskOptions"] == {"Daily": {}}
    assert "pendingSharedTaskIds" not in confirmed


@pytest.mark.parametrize("first", scopes.SCOPES)
def test_confirm_both_scopes_before_discarding_legacy_values(interface, first):
    interface.resource[0].option.append("Delay")
    values = {"Start": {"Delay": {"ms": "10"}}, "Daily": {"Delay": {"ms": "20"}}}
    raw = {
        "taskOrder": list(values),
        "taskOptions": values,
        first: {"Delay": {"ms": "0"}},
    }
    partial = scopes.split_options(raw, interface)
    assert partial["taskOptions"] == values
    assert scopes.split_options(partial, interface) == partial
    pc = scopes.expand_options(partial, interface, "PC", "A")
    android = scopes.expand_options(partial, interface, "Android", "A")
    assert pc["taskOptions"]["Daily"]["Delay"]["ms"] == (
        "0" if first == "controllerOptions" else "20"
    )
    assert android["taskOptions"]["Daily"]["Delay"]["ms"] == (
        "0" if first == "resourceOptions" else "20"
    )
    other = next(k for k in scopes.SCOPES if k != first)
    partial[other] = {"Delay": {"ms": "30"}}
    resolved = scopes.split_options(partial, interface)
    assert resolved["taskOptions"] == {"Start": {}, "Daily": {}}
    assert (
        scopes.expand_options(resolved, interface, "PC", "A")["taskOptions"]["Start"]
        == resolved["controllerOptions"]
    )


def test_account_secret_round_trip_does_not_mutate_interface(
    tmp_path, interface, monkeypatch
):
    from auto_mas_core.host import utils

    monkeypatch.setattr(scopes, "view_dir", lambda _: tmp_path)
    monkeypatch.setattr(scopes, "load_interface_model_cached", lambda _: interface)
    monkeypatch.setattr(utils, "dpapi_encrypt", lambda _: "sealed")
    monkeypatch.setattr(utils, "dpapi_decrypt", lambda _: "demo")
    raw = legacy()
    unchanged = json.loads(scopes.prepare_snapshot("script", json.dumps(raw)))
    assert "resourceOptions" not in unchanged
    assert unchanged["taskOptions"]["Daily"]["Login"]["token"] == ""
    assert "demo" not in json.dumps(unchanged)
    raw["resourceOptions"] = {"Login": {"token": "demo"}}
    stored = scopes.prepare_snapshot("script", json.dumps(raw))
    assert "demo" not in stored
    assert not interface.option["Login"].inputs[0].password
    model = scopes.account_interface(interface)
    assert model.option["Login"].inputs[0].password
    expanded = scopes.expand_options(json.loads(stored), model, "PC", "A")
    opened = open_task_snapshot(expanded, model)
    assert opened["taskOptions"]["Daily"]["Login"]["token"] == "demo"
    assert "demo" not in json.dumps(expanded)
    assert snapshot_sealed_values(
        scopes.redaction_snapshot(stored), DPAPI_SECRET_OPENER
    ) == ["demo"]
