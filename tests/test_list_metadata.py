import json

import pytest
from app.config.fields.exposure import is_secret_field
from app.core import Config
from auto_mas_core import TagItem
from test_ui import mount_frontend

from maafw_adapter.config import MaaFWUserConfig


@pytest.mark.asyncio
async def test_list_metadata_preserves_legacy_fields(monkeypatch):
    await mount_frontend(monkeypatch)
    uid, script = await Config.add_script(
        "MaaFW", payload={"Info": {"ProjectLabel": "Demo"}}
    )
    assert script.model_dump(mode="json")["info"]["project_label"] == "Demo"

    _, user = await Config.add_user(str(uid))
    await user.update(
        MaaFWUserConfig.model_validate(
            {"Info": {"Id": "login", "Password": "secret", "Notes": "daily"}}
        )
    )
    data = user.model_dump(mode="json")
    info = data["info"]
    assert info["tags"] == json.loads(data["Info"]["Tag"])
    assert [tag["text"].split("：")[0] for tag in info["tags"]] == [
        "上次",
        "任务",
        "剩余天数",
        "备注",
    ]
    assert (info["id"], info["password"]) == ("login", "secret")
    for field in ("id", "password"):
        assert is_secret_field(type(user.info).model_fields[field])
    stored = await user.to_dict()
    assert {"id", "password", "tags"}.isdisjoint(stored["info"])
    assert stored["Info"]["Id"] != "login"
    assert stored["Info"]["Password"] != "secret"


def test_list_tag_error_preserves_legacy_message(monkeypatch):
    def fail(self):
        raise ValueError("标签生成失败")

    monkeypatch.setattr(MaaFWUserConfig, "getTags", fail)
    user = MaaFWUserConfig()
    assert user.info.tags == [TagItem(text="标签生成失败", color="red")]
    assert user.Info.Tag == "标签生成失败"
