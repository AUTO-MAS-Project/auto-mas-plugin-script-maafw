import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from app.core import Config, Notify, Publisher
from app.core.notify.task_report import PreparedTaskReport
from app.models import config as models
from app.models.notification.channel import DispatchResult
from app.models.task import TaskItem, TaskScriptItem, TaskUserItem
from maafw_interface.runner.models import (
    SERVER_MAINTENANCE,
    MaaFWRunPlan,
    MaaFWRunResult,
)

from maafw_adapter import account_run
from maafw_adapter.config import MaaFWConfig, MaaFWUserConfig
from maafw_adapter.expander import MaaFWExpander
from maafw_adapter.manager import MaaFWEmbeddedManager

CANCELLED = "已取消"
WAITING = "等待"
COMPLETE = "完成"
ERROR = "异常"
SKIPPED = "跳过"


async def _run_fixture(monkeypatch, count, policy):
    setting = models.GlobalConfig.build(
        payload={"Notify": {"SendTaskResultTime": policy, "IfSendStatistic": False}}
    )
    await setting.activate()
    monkeypatch.setattr(Config, "setting", setting)
    monkeypatch.setattr(Publisher, "send", AsyncMock())
    config = MaaFWConfig.build()
    await config.activate()
    config.Run.RunTimesLimit = 2
    await config.commit()
    for index in range(count):
        config.users.add(
            MaaFWUserConfig,
            payload={
                "info": {"name": f"fixture{index}", "enabled": True, "remained_day": 5}
            },
        )
    await config.users.commit()
    task = TaskItem.build()
    await task.activate()
    sid = task.scripts.add(
        TaskScriptItem,
        payload={"info": {"script_id": str(config.uid), "name": "MFW synthetic"}},
    )
    await task.scripts.commit()
    script = task.scripts[sid]
    await script.set_users(
        [
            TaskUserItem(user_id=str(uid), name=f"fixture{index}")
            for index, uid in enumerate(config.users.keys())
        ]
    )
    await task.set_current_index(0)
    run = MaaFWExpander(script, config)
    run._check = AsyncMock(return_value="Pass")
    run.before_run = AsyncMock()
    run._runtime = SimpleNamespace(root=None, pool_id="synthetic")
    run.archive_user = Mock()
    run._post_run_view_maintenance = AsyncMock()
    return run, script


@pytest.mark.asyncio
@pytest.mark.parametrize(
    (
        "count",
        "policy",
        "scenario",
        "expected_counts",
        "expected_history",
        "expected_attempts",
        "expected_sent",
    ),
    [
        (1, "任何时刻", "stop", (0, 1), ["cancelled"], [1], 1),
        (1, "仅失败时", "stop", (0, 1), ["cancelled"], [1], 1),
        (1, "不推送", "stop", (0, 1), ["cancelled"], [1], 0),
        (3, "任何时刻", "stop", (0, 3), ["cancelled"], [1], 1),
        (1, "仅失败时", "retry-ok", (1, 0), ["error", "success"], [1, 2], 0),
        (1, "仅失败时", "retry-stop", (0, 1), ["error", "cancelled"], [1, 2], 1),
        (1, "仅失败时", "fail", (0, 1), ["error", "error"], [1, 2], 1),
    ],
)
async def test_actual_worker_proxy_report(
    tmp_path,
    monkeypatch,
    count,
    policy,
    scenario,
    expected_counts,
    expected_history,
    expected_attempts,
    expected_sent,
):
    run, script = await _run_fixture(monkeypatch, count, policy)
    run._runtime.root = tmp_path
    history = []
    reports = []
    sent = []
    attempts = []
    entered = asyncio.Event()

    async def save(records, **_kwargs):
        history.extend(str(record.status) for record in records)

    monkeypatch.setattr(account_run, "save_history", save)
    original = Notify.push_proxy_result

    async def spy(**kwargs):
        reports.append(kwargs["report"])
        return await original(**kwargs)

    async def sink(self, payload, *_args, **_kwargs):
        sent.append(payload.text)
        return DispatchResult(queued=True)

    monkeypatch.setattr(Notify, "push_proxy_result", spy)
    monkeypatch.setattr(PreparedTaskReport, "dispatch", sink)
    build = run.build_worker

    def wrapped(user, config, *, device=None):
        worker = build(user, config, device=device)
        worker.check_account = AsyncMock(return_value="Pass")
        worker._shutdown_runner = AsyncMock()
        worker._release_project_path = AsyncMock()
        worker._push_user_statistics = AsyncMock()
        worker._send_success_notify = AsyncMock()
        common = dict(projectName="demo", controllerName="Win32", resourceName="demo")
        worker.run_plan = worker.base_run_plan = MaaFWRunPlan(
            path=str(tmp_path),
            controllerType="Win32",
            resource={"name": "demo"},
            tasks=[{"name": "daily", "entry": "Daily"}],
            **common,
        )
        worker.interface_model = SimpleNamespace()
        worker._ensure_display_hold = Mock()
        for name in (
            "_ensure_workstation_unlocked",
            "_run_pretasks",
            "_prepare_device",
            "_mark_period_tasks_completed",
            "_refresh_run_plan_after_period_update",
            "_refresh_plan",
        ):
            setattr(worker, name, AsyncMock())
        worker._pretasks_need_rerun = AsyncMock(return_value=False)
        worker._reset_client_for_retry = AsyncMock(return_value=(False, False))

        async def native(_device):
            attempt = len(attempts) + 1
            attempts.append(attempt)
            if scenario == "stop" or (scenario == "retry-stop" and attempt == 2):
                entered.set()
                await asyncio.Future()
            if scenario == "retry-ok" and attempt == 2:
                return MaaFWRunResult(success=True, completedTasks=["daily"], **common)
            return MaaFWRunResult(
                success=False, failedTask="daily", errorMessage="synthetic", **common
            )

        worker._run_maafw = native
        return worker

    run.build_worker = wrapped
    run.start()
    try:
        await asyncio.wait_for(
            (entered if scenario.endswith("stop") else run.accomplish).wait(), 5
        )
    finally:
        if run.running:
            await asyncio.wait_for(run.stop(), 5)
    assert history == expected_history
    assert attempts == expected_attempts
    assert len(reports) == 1
    report = reports[0]
    if scenario.endswith("stop"):
        assert [user.status for user in script.user_list] == [CANCELLED] + [WAITING] * (
            count - 1
        )
        assert script.status == CANCELLED and run.cancelled
    assert (report.completed_count, report.uncompleted_count) == expected_counts
    assert all(f"fixture{index}:" in report.result for index in range(count))
    assert len(sent) == expected_sent


@pytest.mark.asyncio
async def test_mixed_terminal_counts_preserve_maintenance_attention_and_quota(
    monkeypatch,
):
    run, script = await _run_fixture(monkeypatch, 7, "任何时刻")
    normal, attention, failed, waiting, cancelled, maintenance, quota = script.user_list
    for user, status in zip(
        script.user_list,
        (COMPLETE, COMPLETE, ERROR, WAITING, CANCELLED, SKIPPED, SKIPPED),
        strict=True,
    ):
        await run.record_user_state(user, status=status, reason=f"fixture {status}")
    run._prepared = True
    run._account_admitted = True
    run.begin_time = "00:00:00"
    run._missing_task_user_ids = {attention.user_id}
    run.signal_tracker = SimpleNamespace(
        user_ids=lambda _signal: {maintenance.user_id},
        records=lambda: [SimpleNamespace(signal=SERVER_MAINTENANCE)],
    )
    run._push_signal_notices = AsyncMock()
    monkeypatch.setattr(Notify, "push_proxy_result", AsyncMock())
    await MaaFWEmbeddedManager._settle(run)
    Notify.push_proxy_result.assert_awaited_once()
    report = Notify.push_proxy_result.await_args.kwargs["report"]
    assert (report.completed_count, report.uncompleted_count) == (1, 5)
    assert [user.status for user in script.user_list] == [
        COMPLETE,
        COMPLETE,
        ERROR,
        WAITING,
        CANCELLED,
        SKIPPED,
        SKIPPED,
    ]
    await MaaFWEmbeddedManager._settle(run)
    Notify.push_proxy_result.assert_awaited_once()


@pytest.mark.asyncio
async def test_all_maintenance_still_does_not_send_proxy_report(monkeypatch):
    run, script = await _run_fixture(monkeypatch, 2, "任何时刻")
    for user in script.user_list:
        await run.record_user_state(user, status=SKIPPED, reason="fixture maintenance")
    run._prepared = True
    run._account_admitted = True
    run.signal_tracker = SimpleNamespace(
        user_ids=lambda _signal: {user.user_id for user in script.user_list},
        records=lambda: [SimpleNamespace(signal=SERVER_MAINTENANCE)],
    )
    run._push_signal_notices = AsyncMock()
    monkeypatch.setattr(Notify, "push_proxy_result", AsyncMock())
    await MaaFWEmbeddedManager._settle(run)
    run._push_signal_notices.assert_awaited_once()
    Notify.push_proxy_result.assert_not_awaited()
