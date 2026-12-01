from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio

from krd import tools
from .fakes import FakeRuntime


def day(offset: int = 1) -> str:
    return (date.today() + timedelta(days=offset)).isoformat()


@pytest_asyncio.fixture
async def runtime(tmp_path):
    value = FakeRuntime(tmp_path)
    await value.store.initialize()
    yield value
    await value.close()


@pytest.mark.asyncio
async def test_thread_touch_and_close_accept_reason_alias(runtime):
    event = SimpleNamespace(_krd_runtime=runtime, messages=[])
    thread = await runtime.threads.add("persona-a", {
        "kind": "project", "title": "任务", "dossier": "背景", "next_step": "继续",
    })
    touched = await tools.rhythm_update(event, operations=[{
        "type": "thread_touch", "thread_id": thread["id"], "reason": "做到一半",
    }])
    assert '"ok":true' in touched.replace(" ", "")
    logs = await runtime.store.all("SELECT note FROM thread_logs WHERE thread_id=?", (thread["id"],))
    assert logs[-1]["note"] == "做到一半"

    closed = await tools.rhythm_update(event, operations=[{
        "type": "thread_close", "thread_id": thread["id"], "status": "done", "reason": "收尾",
    }])
    assert '"ok":true' in closed.replace(" ", "")
    row = await runtime.store.one("SELECT status FROM threads WHERE id=?", (thread["id"],))
    assert row["status"] == "done"


@pytest.mark.asyncio
async def test_record_experience_accepts_note_alias(runtime):
    event = SimpleNamespace(_krd_runtime=runtime, messages=[])
    result = await tools.rhythm_update(event, operations=[{
        "type": "record_experience", "date": day(), "note": "一段体验", "kind": "dream",
    }])
    assert '"ok":true' in result.replace(" ", "")
    rows = await runtime.plans.experiences("persona-a", day())
    assert rows[0]["content"] == "一段体验"


@pytest.mark.asyncio
async def test_day_state_accepts_short_aliases(runtime):
    event = SimpleNamespace(_krd_runtime=runtime, messages=[])
    result = await tools.rhythm_update(event, operations=[{
        "type": "day_state", "date": day(), "mood": "平静", "appearance": "外套",
    }])
    assert '"ok":true' in result.replace(" ", "")
    state = await runtime.plans.day_state("persona-a", day())
    assert state["current_mood"] == "平静"
    assert state["current_appearance"] == "外套"


def test_item_patch_accepts_session_alias():
    patch = tools._item_patch({"type": "update_item", "session": "qq:dm:10001"})
    assert patch["target"] == "qq:dm:10001"
    assert "session" not in patch
