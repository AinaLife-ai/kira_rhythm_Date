from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio

from krd.models import KRDError
from .fakes import FakeRuntime


def tomorrow() -> str:
    return (datetime.now().date() + timedelta(days=1)).isoformat()


@pytest_asyncio.fixture
async def runtime(tmp_path):
    value = FakeRuntime(tmp_path)
    await value.store.initialize()
    yield value
    await value.close()


def use_sessions(runtime, names, monkeypatch):
    sessions = [
        SimpleNamespace(sid=sid, session_title=title, adapter_name=adapter)
        for sid, title, adapter in names
    ]

    async def get_sessions(include_content=False, kind=None):
        return sessions

    monkeypatch.setattr(runtime.ctx.session_mgr, "get_sessions", get_sessions)
    original = runtime.ctx.adapter_mgr.get_adapter

    def get_adapter(name):
        if name == "off":
            return None
        return original(name)

    monkeypatch.setattr(runtime.ctx.adapter_mgr, "get_adapter", get_adapter)


@pytest.mark.asyncio
async def test_session_catalog_marks_online_state_and_selection_skips_offline(runtime, monkeypatch):
    use_sessions(runtime, [
        ("qq:dm:10001", "在线会话", "qq"),
        ("off:gm:20002", "离线会话", "off"),
    ], monkeypatch)

    options = await runtime.policy.session_options("persona-a", "planning")
    assert [(item["sid"], item["online"]) for item in options] == [
        ("qq:dm:10001", True), ("off:gm:20002", False),
    ]
    catalog = await runtime.policy.session_catalog("persona-a")
    assert [(item["sid"], item["online"]) for item in catalog] == [
        ("qq:dm:10001", True), ("off:gm:20002", False),
    ]
    assert await runtime.policy.select_session("persona-a", "planning") == "qq:dm:10001"
    assert await runtime.policy.require_target("persona-a", "", "planning") == "qq:dm:10001"

    # Explicit targets are not silently rewritten; the dispatch step still reports offline.
    assert await runtime.policy.require_target("persona-a", "off:gm:20002", "planning") == "off:gm:20002"

    original = runtime.ctx.adapter_mgr.get_adapter
    monkeypatch.setattr(runtime.ctx.adapter_mgr, "get_adapter", lambda name: None)
    assert await runtime.policy.select_session("persona-a", "planning") is None
    with pytest.raises(KRDError) as error:
        await runtime.policy.require_target("persona-a", "", "planning")
    assert error.value.code == "no_available_session"
    monkeypatch.setattr(runtime.ctx.adapter_mgr, "get_adapter", original)


@pytest.mark.asyncio
async def test_offline_review_target_falls_back_to_online_planning_pool(runtime, monkeypatch):
    use_sessions(runtime, [
        ("qq:dm:10001", "在线会话", "qq"),
        ("off:gm:20002", "离线会话", "off"),
    ], monkeypatch)
    run = await runtime.scheduler.trigger_planning(
        "persona-a", "review", tomorrow(), "测试回退", session_id="off:gm:20002")
    assert run["session_id"] == "qq:dm:10001"
    row = await runtime.store.one("SELECT status,error FROM planning_runs WHERE id=?", (run["id"],))
    assert row["status"] == "queued" and not row["error"]


@pytest.mark.asyncio
async def test_offline_review_target_does_not_fall_back_when_disabled(runtime, monkeypatch):
    use_sessions(runtime, [
        ("qq:dm:10001", "在线会话", "qq"),
        ("off:gm:20002", "离线会话", "off"),
    ], monkeypatch)
    await runtime.store.update_config("persona-a", {"offline_session_fallback": False}, 0)
    run = await runtime.scheduler.trigger_planning(
        "persona-a", "review", tomorrow(), "测试不回退", session_id="off:gm:20002")
    assert run["session_id"] == "off:gm:20002"
    assert run["status"] == "failed"
    row = await runtime.store.one("SELECT status,error FROM planning_runs WHERE id=?", (run["id"],))
    assert row["status"] == "failed" and "adapter_offline" in row["error"]
