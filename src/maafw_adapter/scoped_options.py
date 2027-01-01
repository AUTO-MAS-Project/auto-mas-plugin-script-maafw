"""账号保存资源包和控制器选项，建计划时才展开到当前任务。"""

from __future__ import annotations

import json
from typing import Any

from maafw_interface.host.default_snapshot import is_empty_task_snapshot
from maafw_interface.host.option_secrets import seal_task_snapshot
from maafw_interface.interface.loader import load_interface_model_cached
from maafw_interface.interface.models import (
    MaaFWInterface,
    is_pretask_task_name,
    resolve_task_instance_name,
)
from maafw_interface.interface.task_config import (
    build_global_option_map,
    mirror_global_options_to_tasks,
    normalize_task_options_by_task,
)
from maafw_interface.native.layout import view_dir
from maafw_interface.runner.run_plan import MAAFW_DIRECT_CONTROLLER_TYPES

SCOPES = ("resourceOptions", "controllerOptions")


def redaction_snapshot(raw: Any) -> Any:
    """公共日志打码器只遍历任务表和全局表。兼顾已被新版项目移除的密码字段。"""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return raw
    if not isinstance(raw, dict) or not any(key in raw for key in SCOPES):
        return raw
    values = raw.get("taskOptions")
    groups = list(values.values()) if isinstance(values, dict) else []
    groups.extend(raw[key] for key in SCOPES if key in raw)
    return {**raw, "taskOptions": dict(enumerate(groups))}


def account_interface(interface: MaaFWInterface) -> MaaFWInterface:
    """部分项目用 secret 声明口令。只调整本次使用的副本，不修改缓存。"""
    options = {}
    for name, option in interface.option.items():
        inputs = option.inputs or []
        if any(
            getattr(item, "secret", False) is True and not item.password
            for item in inputs
        ):
            options[name] = option.model_copy(
                update={
                    "inputs": [
                        item.model_copy(update={"password": True, "default": None})
                        if getattr(item, "secret", False) is True
                        else item
                        for item in inputs
                    ]
                }
            )
    if not options:
        return interface
    return interface.model_copy(update={"option": {**interface.option, **options}})


def names(interface: MaaFWInterface, roots: list[str] | None) -> set[str]:
    # 复用解析库对 case 嵌套、循环引用与不支持类型的处理。
    return set(
        build_global_option_map(interface.model_copy(update={"global_option": roots}))
    )


def shared_names(interface: MaaFWInterface) -> dict[str, set[str]]:
    return {
        key: names(interface, [n for owner in owners for n in owner.option or []])
        for key, owners in zip(
            SCOPES, (interface.resource, interface.controller), strict=True
        )
    }


def queue_only(snapshot: dict[str, Any], interface: MaaFWInterface) -> dict[str, Any]:
    """模板及跨账号复制不携带共享字段，旧队列中有冲突的副本也要隔离。"""
    data = {k: v for k, v in snapshot.items() if k not in SCOPES}
    hidden = data.pop("pendingSharedTaskIds", [])
    if hidden:
        data["taskOptions"] = {
            k: v
            for k, v in data.get("taskOptions", {}).items()
            if k not in hidden or k in data.get("taskOrder", [])
        }
    shared = set().union(*shared_names(interface).values())
    if not shared:
        return data
    own = {task.name: names(interface, task.option) for task in interface.task}
    values = dict(data.get("taskOptions", {}))
    for task_id, opts in values.items():
        if is_pretask_task_name(task_id):
            continue
        task = resolve_task_instance_name(task_id, own)
        values[task_id] = {
            k: v
            for k, v in opts.items()
            if k not in shared or k in own.get(task, set())
        }
    return {**data, "taskOptions": values}


def split_options(
    snapshot: dict[str, Any],
    interface: MaaFWInterface,
    *,
    conflicts: set[str] | None = None,
    importing: bool = False,
) -> dict[str, Any]:
    """旧队列不自动迁移。仅在显式导入外壳时提取外壳记录的共享值。"""
    groups = shared_names(interface)
    shared = set().union(*groups.values())
    if not shared or not snapshot:
        return snapshot
    tasks = {task.name: task for task in interface.task}
    own = {name: names(interface, task.option) for name, task in tasks.items()}
    values = dict(snapshot.get("taskOptions", {}))
    candidates: dict[str, dict[str, Any]] = {}
    order = snapshot.get("taskOrder", [])
    hidden = set(snapshot.get("pendingSharedTaskIds", [])) - set(order)
    for task_id in [*order, *hidden]:
        task = resolve_task_instance_name(task_id, tasks)
        if is_pretask_task_name(task_id):
            continue
        for key, value in values.get(task_id, {}).items():
            if key in shared and key not in own.get(task, set()):
                candidates.setdefault(key, {})[task_id] = value
    result = dict(snapshot)
    saved = {section: dict(snapshot.get(section, {})) for section in groups}
    for key, by_task in candidates.items():
        pending = [
            section
            for section, keys in groups.items()
            if key in keys and key not in saved[section]
        ]
        if pending and not importing:
            if conflicts is not None:
                conflicts.add(key)
            continue
        nonempty = [
            v
            for v in by_task.values()
            if not isinstance(v, dict) or any(x != "" for x in v.values())
        ]
        # 两层同名时，先确认的一层不能清掉另一层仍需选择的来源。
        if pending and nonempty and any(v != nonempty[0] for v in nonempty):
            if conflicts is not None:
                conflicts.add(key)
            continue
        if nonempty:
            for section in pending:
                saved[section][key] = nonempty[0]
        for task_id in by_task:
            values[task_id] = {k: v for k, v in values[task_id].items() if k != key}
    result.update({k: v for k, v in saved.items() if v})
    for task_id in hidden:
        if not values.get(task_id):
            values.pop(task_id, None)
    result.pop("pendingSharedTaskIds", None)
    if remaining := sorted(hidden & values.keys()):
        result["pendingSharedTaskIds"] = remaining
    return {**result, "taskOptions": values}


def prepare_snapshot(script_id: str, raw: str, *, previous: str | None = None) -> str:
    """和公共库一样先双写全局值，再通过同一个口令处理入口加密。"""
    data = json.loads(raw)
    root = view_dir(script_id)
    if not root.is_dir() and not any(k in data for k in SCOPES):
        return raw
    interface = account_interface(load_interface_model_cached(root))
    # 公共库为新账号填默认队列时会把默认值展开到每个任务。它们不是旧账号的选择。
    if (
        previous is not None
        and is_empty_task_snapshot(previous)
        and not data.get("keepUnchecked")
        and not any(key in data for key in SCOPES)
        and data.get("taskOptions")
        == normalize_task_options_by_task({}, data.get("taskOrder", []), interface)
    ):
        data = queue_only(data, interface)
    else:
        data = split_options(data, interface)
    sections = {k: data.pop(k) for k in SCOPES if k in data}
    # 共享表使用与单个任务相同的选项结构，仅借用映射，不创建虚拟队列项。
    sealed = seal_task_snapshot({"taskOptions": sections}, interface)["taskOptions"]
    data = seal_task_snapshot(
        mirror_global_options_to_tasks(data, interface), interface
    )
    return json.dumps({**data, **sealed}, ensure_ascii=False)


def expand_options(
    snapshot: dict[str, Any],
    interface: MaaFWInterface,
    controller: str | None,
    resource: str | None,
) -> dict[str, Any]:
    """在解密前展开，沿用运行器的密码打码和选项校验。"""
    if not snapshot:
        return snapshot
    data = snapshot
    if not controller:
        controller = next(
            (
                item.name
                for item in interface.controller
                if item.type in MAAFW_DIRECT_CONTROLLER_TYPES
            ),
            None,
        )
    shared = {}
    active: dict[str, str] = {}
    for section, owners, selected in (
        ("resourceOptions", interface.resource, resource),
        ("controllerOptions", interface.controller, controller),
    ):
        owner = next((o for o in owners if o.name == selected), None)
        if owner:
            declared = names(interface, owner.option)
            active.update(dict.fromkeys(declared, section))
            shared.update(
                {k: v for k, v in data.get(section, {}).items() if k in declared}
            )
    if not shared:
        return data
    values = dict(data.get("taskOptions", {}))
    tasks = {task.name: task for task in interface.task}
    confirmed = {key for key, section in active.items() if key in data.get(section, {})}
    for task_id in data.get("taskOrder", []):
        task = tasks.get(resolve_task_instance_name(task_id, tasks))
        if not task or is_pretask_task_name(task_id):
            continue
        local = values.get(task_id, {})
        # 原任务值只在尚未确认的生效层兜底。任务自己声明的覆盖始终优先。
        if confirmed.intersection(local):
            own = names(interface, task.option)
            local = {k: v for k, v in local.items() if k not in confirmed or k in own}
        values[task_id] = {**shared, **local}
    return {**data, "taskOptions": values}
