"""失败通知每份只带最后一张截图：账号级「统计信息」与托管级「代理结果」。"""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from auto_mas_core.host.core import Notify
from maafw_interface.host.attempt_ledger import MaaFWAttemptLedger

from maafw_adapter.account_run import MaaFWPluginAutoProxyTask
from maafw_adapter.manager import MaaFWEmbeddedManager


def account(tmp_path, name, attempts, *, run_complete=False):
    """``attempts``：每次尝试里失败的任务名；截图内容就是「账号-第几次-任务」。"""

    ledger = MaaFWAttemptLedger()
    for number, tasks in enumerate(attempts, start=1):
        shots = []
        for task in tasks:
            path = tmp_path / f"{name}-{number}-{task}.png"
            path.write_bytes(path.stem.encode())
            shots.append((task, path))
        ledger.record(
            number,
            status_key=None,
            attempt=number,
            title=f"第 {number} 次尝试",
            completed=[],
            failure="失败",
            maintenance=False,
            screenshots=shots,
        )
    return SimpleNamespace(
        _ledger=ledger,
        run_complete=run_complete,
        cur_user_item=SimpleNamespace(name=name),
        cur_user_uid=name,
        signal_tracker=SimpleNamespace(freeze_user_screenshots=AsyncMock()),
        _append_log=Mock(),
    )


async def freeze(worker):
    await MaaFWPluginAutoProxyTask._freeze_notification_images(worker)
    return MaaFWPluginAutoProxyTask.report_screenshots(worker)


@pytest.mark.asyncio
async def test_account_report_keeps_only_last_screenshot(tmp_path):
    worker = account(tmp_path, "A", [["甲", "乙"], ["甲", "乙"]])
    shots = await freeze(worker)
    assert [data.decode() for _, data in shots] == ["A-2-乙"]
    assert "乙" in shots[0][0]
    # 只是通知不带，原图都还在
    assert len(list(tmp_path.glob("*.png"))) == 4


@pytest.mark.asyncio
async def test_successful_account_has_no_screenshot(tmp_path):
    assert await freeze(account(tmp_path, "A", [["甲"]], run_complete=True)) == []


@pytest.mark.asyncio
async def test_script_report_keeps_only_last_screenshot(tmp_path, monkeypatch):
    shots = []
    for name in "AB":
        shots += await freeze(account(tmp_path, name, [["甲"], ["乙"]]))
    push = AsyncMock()
    monkeypatch.setattr(Notify, "push_proxy_result", push)
    manager = SimpleNamespace(
        task_info=SimpleNamespace(mode="AutoProxy"),
        script_info=SimpleNamespace(name="MFW", user_list=[], result=""),
        begin_time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        signal_tracker=SimpleNamespace(records=lambda: []),
        send_notice=AsyncMock(),
        _missing_task_user_ids=set(),
        _user_report_lines={},
        _run_incident_notices=[],
        _missing_task_notices=[],
        _failure_screenshots=shots,
    )
    await MaaFWEmbeddedManager._push_proxy_report(
        manager, error_users=[], completed_users=[], maintenance_users=[]
    )
    manager.send_notice.assert_not_awaited()
    (image,) = push.await_args.kwargs["images"]
    # 不是真图片，宿主转码失败后原样保留字节，正好用来认是哪一张
    assert image.data.decode() == "B-2-乙"
    assert image.alt.startswith("B · ")
