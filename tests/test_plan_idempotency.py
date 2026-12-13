from __future__ import annotations

import json
import time
from datetime import date, datetime, time as clock
from unittest.mock import patch

import pytest
import pytest_asyncio

from krd.models import KRDError
from .fakes import FakeRuntime

def day(offset: int = 0) -> str:
    return (datetime.combine(date.today(), clock(12)) + __import__("datetime").timedelta(days=offset)).date().isoformat()

def stage() -> float:
    return datetime.combine(date.today(), clock(12)).timestamp()

def items(titles=("棺材", "健身房"), targets=("qq:dm:10001", "qq:dm:10001")):
    return [{"title": title, "schedule": {"type": "exact", "at": f"23:{10 + index * 10}"}, "target": target}
            for index, (title, target) in enumerate(zip(titles, targets))]

@pytest_asyncio.fixture
async def runtime(tmp_path):
    value = FakeRuntime(tmp_path)
    await value.store.initialize()
    await value.store.update_config("persona-a", {"auto_plan": False}, 0)
    yield value
    await value.close()

async def create(runtime, payload=None, *, revision=0):
    payload = payload or {"date": day(), "title": "T", "blocks": [{"title": "B", "items": items()}]}
    with patch("krd.plans.now", return_value=stage()):
        return await runtime.plans.apply_plan("persona-a", payload, actor="bot", expected_revision=revision)

@pytest.mark.asyncio
async def test_revision_without_ids_reuses_identity(runtime):
    first = await create(runtime)
    again = await create(runtime, revision=1)
    assert again["revision"] == 2 and again["no_change"] is True and again["diff"] == []
    rows = await runtime.store.all("SELECT id,state FROM items WHERE plan_id=?", (first["plan"]["id"],))
    assert [row["state"] for row in rows] == ["scheduled", "scheduled"]
    assert {row["id"] for row in rows} == {item["id"] for block in first["plan"]["blocks"] for item in block["items"]}

@pytest.mark.asyncio
async def test_revision_rename_and_move_keep_identity(runtime):
    first = await create(runtime)
    renamed = await create(runtime, {"date": day(), "title": "T", "blocks": [{"title": "B", "items": [
        {"title": "renamed", "schedule": {"type": "exact", "at": "23:10"}, "target": "qq:dm:10001"},
        {"title": "健身房", "schedule": {"type": "exact", "at": "23:20"}, "target": "qq:dm:10001"}]}]}, revision=1)
    assert renamed["no_change"] is False
    moved = await create(runtime, {"date": day(), "title": "T", "blocks": [{"title": "B", "items": [
        {"title": "renamed", "schedule": {"type": "exact", "at": "23:40"}, "target": "qq:dm:10001"},
        {"title": "健身房", "schedule": {"type": "exact", "at": "23:20"}, "target": "qq:dm:10001"}]}]}, revision=2)
    assert moved["no_change"] is False
    rows = await runtime.store.all("SELECT id,state FROM items WHERE plan_id=?", (first["plan"]["id"],))
    assert len(rows) == 2 and all(row["state"] == "scheduled" for row in rows)

@pytest.mark.asyncio
async def test_multi_occurrence_window_resubmission_reuses_ids_and_times(runtime):
    schedule = {"type": "window", "start": "13:00", "end": "13:30",
                "window_mode": "interval_random", "occurrences": 3, "interval_seconds": [300, 600]}
    payload = {"date": day(), "title": "T", "blocks": [{"title": "B", "items": [
        {"title": "喝水", "schedule": schedule, "target": "qq:dm:10001"},
        {"title": "看直播", "schedule": {"type": "exact", "at": "23:40"}, "target": "qq:dm:10001"}]}]}
    first = await create(runtime, payload)
    before = sorted(item["scheduled_at"] for item in first["plan"]["blocks"][0]["items"]
                    if item["title"] == "喝水")
    second = await create(runtime, payload, revision=1)
    items = second["plan"]["blocks"][0]["items"]
    after = sorted(item["scheduled_at"] for item in items if item["title"] == "喝水")
    assert second["no_change"] is True and second["diff"] == []
    assert len(items) == 4 and before == after
    assert len({item["id"] for item in items}) == 4


@pytest.mark.asyncio
async def test_ambiguous_duplicate_titles_are_not_merged(runtime):
    await create(runtime)
    payload = {"date": day(), "title": "T", "blocks": [{"title": "B", "items": [
        {"title": "棺材", "schedule": {"type": "exact", "at": "23:50"}, "target": "qq:dm:10001"},
        {"title": "棺材", "schedule": {"type": "exact", "at": "23:55"}, "target": "qq:dm:10001"}]}]}
    result = await create(runtime, payload, revision=1)
    added = [change for change in result["diff"] if change["op"] == "added"]
    assert len(added) == 2

@pytest.mark.asyncio
async def test_terminal_item_is_not_reused(runtime):
    first = await create(runtime)
    item = first["plan"]["blocks"][0]["items"][0]
    await runtime.store.execute("UPDATE items SET state='triggered' WHERE id=?", (item["id"],))
    again = await create(runtime, revision=1)
    rows = await runtime.store.all("SELECT id,state FROM items WHERE id=?", (item["id"],))
    assert rows and rows[0]["state"] == "triggered"
    assert any(change["op"] == "added" for change in again["diff"])

@pytest.mark.asyncio
async def test_triggered_item_resubmitted_with_id_is_unchanged(runtime):
    first = await create(runtime)
    item = first["plan"]["blocks"][0]["items"][0]
    await runtime.store.execute("UPDATE items SET state='triggered' WHERE id=?", (item["id"],))
    payload = {"date": day(), "title": "T", "blocks": [{"title": "B", "items": [
        {"id": item["id"], "title": item["title"], "schedule": item["schedule"], "target": item["target"]},
        {"id": first["plan"]["blocks"][0]["items"][1]["id"], "title": "健身房",
         "schedule": {"type": "exact", "at": "23:20"}, "target": "qq:dm:10001"}]}]}
    result = await create(runtime, payload, revision=1)
    assert result["no_change"] is True and result["diff"] == []


@pytest.mark.asyncio
async def test_running_item_is_not_cancelled(runtime):
    first = await create(runtime)
    item = first["plan"]["blocks"][0]["items"][0]
    await runtime.store.execute("UPDATE items SET state='running' WHERE id=?", (item["id"],))
    result = await create(runtime, {"date": day(), "title": "T", "blocks": [{"title": "B", "items": [
        {"title": "健身房", "schedule": {"type": "exact", "at": "23:20"}, "target": "qq:dm:10001"}]}]}, revision=1)
    row = await runtime.store.one("SELECT state FROM items WHERE id=?", (item["id"],))
    assert row["state"] == "running"
    assert any(warning["code"] == "item_in_flight" for warning in result["warnings"])

@pytest.mark.asyncio
async def test_removed_block_keeps_running_item_visible(runtime):
    first = await create(runtime)
    item = first["plan"]["blocks"][0]["items"][0]
    await runtime.store.execute("UPDATE items SET state='running' WHERE id=?", (item["id"],))
    await create(runtime, {"date": day(), "title": "T", "blocks": [{"title": "新组", "items": [
        {"title": "新项一", "schedule": {"type": "exact", "at": "23:40"}, "target": "qq:dm:10001"},
        {"title": "新项二", "schedule": {"type": "exact", "at": "23:50"}, "target": "qq:dm:10001"}]}]}, revision=1)
    block = await runtime.store.one(
        "SELECT meta_json FROM blocks WHERE id=?", (first["plan"]["blocks"][0]["id"],))
    assert '"archived":true' not in block["meta_json"].replace(" ", "")
    row = await runtime.store.one("SELECT state FROM items WHERE id=?", (item["id"],))
    assert row["state"] == "running"


@pytest.mark.asyncio
async def test_window_occurrences_are_preserved_and_validated(runtime):
    payload = {"date": day(), "title": "T", "blocks": [{"title": "B", "items": [
        {"title": "喝水", "schedule": {"type": "window", "start": "13:00", "end": "13:30",
                                       "occurrences": 3}, "target": "qq:dm:10001"},
        {"title": "看直播", "schedule": {"type": "exact", "at": "23:40"}, "target": "qq:dm:10001"}]}]}
    first = await create(runtime, payload)
    assert len([item for item in first["plan"]["blocks"][0]["items"] if item["title"] == "喝水"]) == 3
    payload["blocks"][0]["items"][0]["schedule"]["window_mode"] = "interval_random"
    payload["blocks"][0]["items"][0]["schedule"]["occurrences"] = "x"
    with pytest.raises(KRDError) as error:
        await create(runtime, payload, revision=1)
    assert error.value.code == "invalid_occurrences"


@pytest.mark.asyncio
async def test_merge_mode_is_rejected(runtime):
    with patch("krd.plans.now", return_value=stage()):
        with pytest.raises(KRDError):
            await runtime.plans.apply_plan("persona-a", {"date": day(), "title": "T", "blocks": [
                {"title": "B", "items": items()}]}, actor="bot", mode="merge", expected_revision=0)

@pytest.mark.asyncio
async def test_source_run_id_is_recorded(runtime):
    with patch("krd.plans.now", return_value=stage()):
        await runtime.plans.apply_plan("persona-a", {"date": day(), "title": "T", "blocks": [
            {"title": "B", "items": items()}]}, actor="bot", expected_revision=0, run_id="run_demo")
    row = await runtime.store.one("SELECT source_run_id FROM plan_revisions ORDER BY revision DESC LIMIT 1")
    assert row["source_run_id"] == "run_demo"

@pytest.mark.asyncio
async def test_offline_item_defers_then_becomes_missed(runtime):
    first = await create(runtime)
    item = first["plan"]["blocks"][0]["items"][0]
    await runtime.store.execute("UPDATE items SET scheduled_at=? WHERE id=?", (time.time() - 2, item["id"]))
    runtime.ctx.adapter_mgr.adapter.is_running = False
    await runtime.scheduler.dispatch_due()
    row = await runtime.store.one("SELECT state FROM items WHERE id=?", (item["id"],))
    assert row["state"] == "scheduled"
    assert await runtime.store.all("SELECT id FROM runs WHERE item_id=?", (item["id"],)) == []

    await runtime.store.execute("UPDATE items SET scheduled_at=? WHERE id=?", (time.time() - 5000, item["id"]))
    await runtime.scheduler.dispatch_due()
    row = await runtime.store.one("SELECT state FROM items WHERE id=?", (item["id"],))
    assert row["state"] == "missed"

@pytest.mark.asyncio
async def test_tool_reports_no_change_without_new_items(runtime):
    from types import SimpleNamespace
    from krd import tools
    event = SimpleNamespace(_krd_runtime=runtime, messages=[])
    first = json.loads(await tools.rhythm_plan(event, plans=[{"date": day(), "title": "T", "blocks": [
        {"title": "B", "items": items()}]}]))
    assert first["ok"] and first["days"][0]["no_change"] is False
    second = json.loads(await tools.rhythm_plan(event, plans=[{"date": day(), "title": "T", "blocks": [
        {"title": "B", "items": items()}], "expected_revision": 1}]))
    assert second["no_change"] is True
    assert second["days"][0].get("diff", []) == []


@pytest.mark.asyncio
async def test_create_on_existing_auto_converts_and_records_version(runtime):
    from types import SimpleNamespace
    from krd import tools
    event = SimpleNamespace(_krd_runtime=runtime, messages=[])
    plan = {"date": day(), "title": "T", "blocks": [{"title": "B", "items": items()}]}
    first = json.loads(await tools.rhythm_plan(event, plans=[plan], mode="create"))
    assert first["ok"] and first["days"][0]["revision"] == 1
    changed = json.loads(json.dumps(plan))
    changed["blocks"][0]["items"][0]["schedule"]["at"] = "23:55"
    changed["expected_revision"] = 1
    converted = json.loads(await tools.rhythm_plan(event, plans=[changed], mode="create"))
    assert converted["ok"] and converted["days"][0]["revision"] == 2
    assert converted["days"][0]["auto_converted"] is True
    assert converted["days"][0]["no_change"] is False
    assert "已自动按「修订」处理" in converted["hint"]
    assert "下次修改已有计划时请用 mode=revise" in converted["hint"]
    assert "直接" not in converted["hint"]
    rows = await runtime.store.all("SELECT revision,auto_converted FROM plan_revisions ORDER BY revision")
    assert [(row["revision"], row["auto_converted"]) for row in rows] == [(1, 0), (2, 1)]


@pytest.mark.asyncio
async def test_create_on_existing_same_content_reports_already_effective(runtime):
    from types import SimpleNamespace
    from krd import tools
    event = SimpleNamespace(_krd_runtime=runtime, messages=[])
    plan = {"date": day(), "title": "T", "blocks": [{"title": "B", "items": items()}]}
    await tools.rhythm_plan(event, plans=[plan], mode="create")
    again = json.loads(await tools.rhythm_plan(event, plans=[dict(plan, expected_revision=1)], mode="create"))
    assert again["ok"] and again["already_effective"] is True and again["no_change"] is True
    assert again["days"][0]["revision"] == 2
    assert again["days"][0]["items"] == 2 and len(again["days"][0]["titles"]) == 2
    assert "已确认生效" in again["hint"]
    assert len(await runtime.store.all("SELECT revision FROM plan_revisions")) == 2


@pytest.mark.asyncio
async def test_every_submission_writes_a_revision(runtime):
    from types import SimpleNamespace
    from krd import tools
    event = SimpleNamespace(_krd_runtime=runtime, messages=[])
    plan = {"date": day(), "title": "T", "blocks": [{"title": "B", "items": items()}]}
    await tools.rhythm_plan(event, plans=[plan], mode="create")
    for revision in (1, 2, 3):
        out = json.loads(await tools.rhythm_plan(
            event, plans=[dict(plan, expected_revision=revision)], mode="revise"))
        assert out["ok"] and out["days"][0]["no_change"] is True
    rows = await runtime.store.all("SELECT revision FROM plan_revisions ORDER BY revision")
    assert [row["revision"] for row in rows] == [1, 2, 3, 4]


@pytest.mark.asyncio
async def test_create_with_stale_revision_stays_a_conflict(runtime):
    from types import SimpleNamespace
    from krd import tools
    event = SimpleNamespace(_krd_runtime=runtime, messages=[])
    plan = {"date": day(), "title": "T", "blocks": [{"title": "B", "items": items()}]}
    first = json.loads(await tools.rhythm_plan(event, plans=[plan], mode="create"))
    created = first["days"][0]
    target = (await runtime.plans.get_plan(created["plan_id"], "persona-a"))["blocks"][0]["items"][0]
    await runtime.plans.delete_item("persona-a", target["id"], actor="user")
    result = json.loads(await tools.rhythm_plan(
        event, plans=[dict(plan, expected_revision=created["revision"])], mode="create"))
    assert result["error"]["code"] == "revision_conflict"
    assert result["error"]["details"]["current_revision"] == created["revision"] + 1
    revisions = await runtime.store.all("SELECT revision FROM plan_revisions ORDER BY revision")
    assert [row["revision"] for row in revisions] == [1, 2]


@pytest.mark.asyncio
async def test_create_with_current_revision_converts(runtime):
    from types import SimpleNamespace
    from krd import tools
    event = SimpleNamespace(_krd_runtime=runtime, messages=[])
    plan = {"date": day(), "title": "T", "blocks": [{"title": "B", "items": items()}]}
    first = json.loads(await tools.rhythm_plan(event, plans=[plan], mode="create"))
    converted = json.loads(await tools.rhythm_plan(
        event, plans=[dict(plan, expected_revision=first["days"][0]["revision"])], mode="create"))
    assert converted["ok"] and converted["days"][0]["auto_converted"] is True
    assert converted["days"][0]["revision"] == 2


@pytest.mark.asyncio
async def test_create_missing_on_existing_stays_silent(runtime):
    from types import SimpleNamespace
    from krd import tools
    event = SimpleNamespace(_krd_runtime=runtime, messages=[])
    plan = {"date": day(), "title": "T", "blocks": [{"title": "B", "items": items()}]}
    await tools.rhythm_plan(event, plans=[plan], mode="create")
    before = len(runtime.notices)
    out = json.loads(await tools.rhythm_plan(
        event, plans=[dict(plan, expected_revision=1)], mode="create_missing"))
    assert out["ok"] and out["days"][0]["revision"] == 1
    assert len(await runtime.store.all("SELECT revision FROM plan_revisions")) == 1
    assert [n for n in runtime.notices[before:] if n[0] == "plan_changed"] == []


@pytest.mark.asyncio
async def test_disabling_offline_defer_restores_immediate_failure(runtime):
    first = await create(runtime)
    item = first["plan"]["blocks"][0]["items"][0]
    await runtime.store.execute("UPDATE items SET scheduled_at=? WHERE id=?", (time.time() - 2, item["id"]))
    revision = await runtime.store.config_revision("persona-a")
    await runtime.store.update_config("persona-a", {"defer_offline_items": False}, revision)
    runtime.ctx.adapter_mgr.adapter.is_running = False
    await runtime.scheduler.dispatch_due()
    row = await runtime.store.one("SELECT state FROM items WHERE id=?", (item["id"],))
    assert row["state"] == "failed"


@pytest.mark.asyncio
async def test_item_context_carries_now_and_lateness(runtime):
    first = await create(runtime)
    item = first["plan"]["blocks"][0]["items"][0]
    await runtime.store.execute("UPDATE items SET scheduled_at=? WHERE id=?", (time.time() - 90, item["id"]))
    prompt = await runtime.context_builder.item_prompt({"persona_id": "persona-a", "kind": "item", "item_id": item["id"]})
    payload = json.loads(prompt.split("\n", 1)[1])
    assert payload["now"]
    assert payload["late_seconds"] >= 90
