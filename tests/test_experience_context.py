from __future__ import annotations

import json
from datetime import date, datetime, time
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import pytest_asyncio

from krd import tools
from .fakes import FakeRuntime, create_due_plan

def today() -> str:
    return date.today().isoformat()

@pytest_asyncio.fixture
async def runtime(tmp_path):
    value = FakeRuntime(tmp_path)
    await value.store.initialize()
    yield value
    await value.close()

async def make_plan(runtime, *, experiences: list[tuple[str, str, str]] | None = None):
    """Create a small today plan and optionally attach (item-index, kind, text)."""
    payload = {"date": today(), "title": "体验测试", "blocks": [{"title": "上午", "items": [
        {"title": "做梦", "instruction": "记录梦", "schedule": {"type": "exact", "at": "18:00"},
         "target": "qq:dm:10001", "interaction": "silent"},
        {"title": "整理书桌", "instruction": "收干净", "schedule": {"type": "exact", "at": "20:00"},
         "target": "qq:dm:10001"},
    ]}]}
    with patch("krd.plans.now", return_value=datetime.combine(date.today(), time(12)).timestamp()):
        result = await runtime.plans.apply_plan("persona-a", payload, actor="user", expected_revision=0)
    items = result["plan"]["blocks"][0]["items"]
    await runtime.store.execute("UPDATE items SET state='triggered_silent' WHERE id=?", (items[0]["id"],))
    for index, kind, text in experiences or []:
        await runtime.plans.record_experience(
            "persona-a", today(), text, kind=kind, item_id=items[index]["id"])
    return result["plan"], items

@pytest.mark.asyncio
async def test_agenda_without_experiences_is_unchanged(runtime):
    await make_plan(runtime)
    config = await runtime.store.get_config("persona-a")
    text = await runtime.context_builder.compact_state("persona-a", config=config)
    assert "[KRD Agenda]" in text
    assert "exp:" not in text
    assert "more experiences" not in text


@pytest.mark.asyncio
async def test_agenda_attaches_linked_experiences_and_unlinked_day_state(runtime):
    plan, items = await make_plan(runtime, experiences=[
        (0, "dream", "梦见海边捡到一台旧相机，镜头里还有没冲洗的胶片。"),
        (0, "note", "醒来后还记得海水的声音。"),
    ])
    await runtime.plans.record_experience("persona-a", today(), "手动补录的体验。", kind="note")
    config = await runtime.store.get_config("persona-a")
    text = await runtime.context_builder.compact_state("persona-a", config=config, current_sid="qq:dm:10001")
    assert "exp: dream · 梦见海边捡到一台旧相机" in text
    assert "exp: note · 醒来后还记得海水的声音。" in text
    assert "未关联" not in text
    assert "exp: note · 手动补录的体验。" in text
    # The unlinked record belongs to DayState, not to either agenda item.
    assert text.index("exp: note · 手动补录的体验。") < text.index("[KRD Agenda]")
    assert text.count("exp:") == 3
    assert f"#{items[0]['id'].split('_', 1)[-1][:8]}" in text

@pytest.mark.asyncio
async def test_agenda_per_item_limit_is_configurable(runtime):
    await make_plan(runtime, experiences=[
        (0, "dream", "第一个梦"),
        (0, "dream", "第二个梦"),
        (0, "dream", "第三个梦"),
    ])
    config, revision = await runtime.store.update_config(
        "persona-a", {"agenda_experience_per_item": 1}, 0)
    text = await runtime.context_builder.compact_state("persona-a", config=config)
    assert text.count("  exp:") == 1
    assert "(+2 more experiences)" in text

    config, _ = await runtime.store.update_config(
        "persona-a", {"agenda_experience_per_item": 2}, revision)
    text = await runtime.context_builder.compact_state("persona-a", config=config)
    assert text.count("  exp:") == 2
    assert "(+1 more experiences)" in text

    config, _ = await runtime.store.update_config(
        "persona-a", {"agenda_experience_per_item": 0}, revision + 1)
    text = await runtime.context_builder.compact_state("persona-a", config=config)
    assert "  exp:" not in text


@pytest.mark.asyncio
async def test_agenda_experience_budget_drops_snippets_before_schedule(runtime):
    await make_plan(runtime, experiences=[(0, "dream", "很长的梦" * 80)])
    config, _ = await runtime.store.update_config(
        "persona-a", {"agenda_max_chars": 600, "agenda_experience_max_chars": 80}, 0)
    text = await runtime.context_builder.compact_state("persona-a", config=config)
    assert "[KRD Agenda]" in text
    assert "做梦" in text and "整理书桌" in text
    assert "  exp:" not in text
    assert "(+1 more experiences)" in text


@pytest.mark.asyncio
async def test_unlinked_experience_line_can_be_disabled(runtime):
    await runtime.plans.record_experience("persona-a", today(), "没有归属的体验。", kind="note")
    config, revision = await runtime.store.update_config(
        "persona-a", {"inject_unlinked_experience": False}, 0)
    text = await runtime.context_builder.compact_state("persona-a", config=config)
    assert "没有归属的体验" not in text
    config, _ = await runtime.store.update_config(
        "persona-a", {"inject_unlinked_experience": True}, revision)
    text = await runtime.context_builder.compact_state("persona-a", config=config)
    assert "exp: note · 没有归属的体验。" in text


@pytest.mark.asyncio
async def test_rhythm_view_exposes_digest_and_resolves_short_item(runtime):
    _, items = await make_plan(runtime, experiences=[(0, "dream", "完整梦境" * 40)])
    event = SimpleNamespace(_krd_runtime=runtime, messages=[])
    today_view = json.loads(await tools.rhythm_view(event, scope="today"))
    experiences = today_view["result"]["experiences"]
    assert experiences and experiences[0]["summary"].endswith("…")
    assert "content" not in experiences[0]
    short = items[0]["id"].split("_", 1)[-1][:8]
    full = json.loads(await tools.rhythm_view(event, scope="experiences", item_id=short))
    assert full["result"][0]["content"].startswith("完整梦境")


@pytest.mark.asyncio
async def test_review_prompt_includes_recent_experiences(runtime):
    plan, _ = await make_plan(runtime, experiences=[(0, "dream", "今天凌晨的梦。")])
    prompt = await runtime.context_builder.review_prompt({
        "persona_id": "persona-a", "kind": "review", "date": plan["date"], "run_id": "review_probe"})
    payload = json.loads(prompt.split("\n", 1)[1])
    assert payload["recent_experiences"][0]["summary"] == "今天凌晨的梦。"


@pytest.mark.asyncio
async def test_review_without_plan_keeps_valid_json(runtime):
    target = today()
    await runtime.plans.record_experience("persona-a", target, "没有计划时的体验。", kind="note")
    prompt = await runtime.context_builder.review_prompt({
        "persona_id": "persona-a", "kind": "review", "date": target, "run_id": "review_missing"})
    payload = json.loads(prompt.split("\n", 1)[1])
    assert payload["status"] == "plan_missing"
    assert payload["recent_experiences"][0]["summary"] == "没有计划时的体验。"


@pytest.mark.asyncio
async def test_review_budget_trims_experiences_without_breaking_json(runtime):
    plan, _ = await make_plan(runtime, experiences=[
        (0, "dream", f"第{index}个很长的梦" + "很长的内容" * 30) for index in range(5)
    ])
    await runtime.store.update_config("persona-a", {"history_char_budget": 600}, 0)
    prompt = await runtime.context_builder.review_prompt({
        "persona_id": "persona-a", "kind": "review", "date": plan["date"], "run_id": "review_budget"})
    payload = json.loads(prompt.split("\n", 1)[1])
    assert isinstance(payload, dict)
    assert payload.get("truncated") is True
    assert len(payload.get("recent_experiences", [])) < 5


@pytest.mark.asyncio
async def test_item_run_experience_auto_binds_item_and_plan_date(runtime):
    plan = await create_due_plan(runtime, count=1)
    item = plan["blocks"][0]["items"][0]
    message = SimpleNamespace(extra={"krd": {
        "run_id": "run_experience", "kind": "item", "persona_id": "persona-a",
        "item_id": item["id"], "plan_id": plan["id"], "date": "",
    }})
    event = SimpleNamespace(_krd_runtime=runtime, messages=[message])
    result = await tools.rhythm_update(event, operations=[{
        "type": "record_experience", "content": "执行时写下的体验。", "kind": "dream",
    }])
    assert '"ok":true' in result.replace(" ", "")
    row = await runtime.store.one(
        "SELECT * FROM experiences WHERE persona_id='persona-a' ORDER BY created_at DESC LIMIT 1")
    assert row["item_id"] == item["id"]
    assert row["date"] == plan["date"]
