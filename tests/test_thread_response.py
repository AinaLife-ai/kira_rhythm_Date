from __future__ import annotations

import time
from datetime import date, timedelta

import pytest
import pytest_asyncio

from krd.models import KRDError
from krd.store import dumps
from .fakes import FakeRuntime


def day(offset: int) -> str:
    return (date.today() + timedelta(days=offset)).isoformat()


@pytest_asyncio.fixture
async def runtime(tmp_path):
    value = FakeRuntime(tmp_path)
    await value.store.initialize()
    yield value
    await value.close()


async def planning_run(runtime, thread_id: str, run_id: str) -> None:
    await runtime.store.execute(
        "INSERT INTO planning_runs(id,trigger_id,persona_id,kind,target_date,session_id,status,"
        "required_thread_ids_json,response_status,reason,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (run_id, f"trigger:{run_id}", "persona-a", "daily", day(2), "qq:dm:10001", "prepared",
         dumps([thread_id]), "pending", "test", time.time()))


@pytest.mark.asyncio
async def test_thread_response_accepts_decision_and_reason_aliases(runtime):
    thread = await runtime.threads.add("persona-a", {
        "kind": "project", "title": "空间那条", "dossier": "背景", "next_step": "发出去",
    })
    await planning_run(runtime, thread["id"], "prn_alias")
    result = await runtime.threads.record_responses("persona-a", "prn_alias", [{
        "thread_id": thread["id"], "decision": "advance", "reason": "已经点出去了",
    }])
    assert result["status"] == "done"
    assert result["recorded"][0]["response"] == "advance"
    assert result["recorded"][0]["note"] == "已经点出去了"


@pytest.mark.asyncio
async def test_latest_response_is_available_for_ui_only(runtime):
    thread = await runtime.threads.add("persona-a", {
        "kind": "project", "title": "空间那条", "dossier": "背景", "next_step": "发出去",
    })
    await planning_run(runtime, thread["id"], "prn_latest")
    await runtime.threads.record_responses("persona-a", "prn_latest", [{
        "thread_id": thread["id"], "response": "advance", "note": "已经点出去了",
    }])
    listed = await runtime.threads.list("persona-a", include_responses=True)
    assert listed[0]["latest_response"]["response"] == "advance"
    assert listed[0]["latest_response"]["note"] == "已经点出去了"
    detail = await runtime.threads.get("persona-a", thread["id"], include_responses=True)
    assert detail["latest_response"]["response"] == "advance"

    plain = await runtime.threads.list("persona-a")
    assert "latest_response" not in plain[0]
    plain_detail = await runtime.threads.get("persona-a", thread["id"])
    assert "latest_response" not in plain_detail


@pytest.mark.asyncio
async def test_thread_response_errors_name_the_expected_fields(runtime):
    thread = await runtime.threads.add("persona-a", {
        "kind": "project", "title": "空间那条", "dossier": "背景", "next_step": "发出去",
    })
    await planning_run(runtime, thread["id"], "prn_errors")
    with pytest.raises(KRDError) as missing_response:
        await runtime.threads.record_responses("persona-a", "prn_errors", [{
            "thread_id": thread["id"], "note": "只有说明",
        }])
    assert "response=advance/defer/waiting/no_change" in str(missing_response.value)
    with pytest.raises(KRDError) as missing_note:
        await runtime.threads.record_responses("persona-a", "prn_errors", [{
            "thread_id": thread["id"], "response": "advance",
        }])
    assert "note" in str(missing_note.value)
