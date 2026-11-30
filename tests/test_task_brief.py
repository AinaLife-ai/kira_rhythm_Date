from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio

from krd import tools
from krd.context import ContextBuilder
from .fakes import FakeRuntime


def day(offset: int) -> str:
    return (date.today() + timedelta(days=offset)).isoformat()


@pytest_asyncio.fixture
async def runtime(tmp_path):
    value = FakeRuntime(tmp_path)
    await value.store.initialize()
    yield value
    await value.close()


async def add_plan(runtime, date_value: str, thread_id: str = ""):
    payload = {"date": date_value, "title": "任务日", "items": [
        {"title": "执行小项", "at": "10:00", "target": "qq:dm:10001",
         "done_when": "完成标准", "materials": "材料路径", "constraints": "边界",
         "thread_id": thread_id},
        {"title": "收尾小项", "at": "20:00", "target": "qq:dm:10001", "thread_id": thread_id},
    ]}
    return await runtime.plans.apply_plan("persona-a", payload, actor="user", expected_revision=0)


@pytest.mark.asyncio
async def test_item_and_thread_brief_fields_roundtrip(runtime):
    result = await add_plan(runtime, day(2))
    item = next(item for item in result["plan"]["blocks"][0]["items"] if item["title"] == "执行小项")
    assert item["done_when"] == "完成标准"
    assert item["materials"] == "材料路径"
    assert item["constraints"] == "边界"

    updated = await runtime.plans.update_item(
        "persona-a", item["id"],
        {"done_when": "新的完成标准", "materials": "新的材料", "constraints": "新的边界"},
        actor="user")
    changed = next(entry for entry in updated["plan"]["blocks"][0]["items"] if entry["id"] == item["id"])
    assert changed["done_when"] == "新的完成标准"
    assert changed["materials"] == "新的材料"
    assert changed["constraints"] == "新的边界"

    thread = await runtime.threads.add("persona-a", {
        "kind": "project", "title": "任务", "dossier": "背景",
        "done_when": "交付", "materials": "草稿", "constraints": "不删改", "next_step": "继续",
    })
    assert thread["done_when"] == "交付" and thread["materials"] == "草稿"
    edited = await runtime.threads.update(
        "persona-a", thread["id"],
        {"done_when": "验收", "materials": "新草稿", "constraints": "不改原文"}, actor="bot")
    assert edited["done_when"] == "验收" and edited["materials"] == "新草稿"
    assert edited["constraints"] == "不改原文"


@pytest.mark.asyncio
async def test_thread_brief_soft_warnings_can_be_fixed_in_the_same_turn(runtime):
    event = SimpleNamespace(_krd_runtime=runtime, messages=[])
    created = json.loads(await tools.rhythm_update(event, operations=[{
        "type": "thread_add", "kind": "project", "title": "缺简报的项目",
        "dossier": "背景", "next_step": "继续",
    }]))
    assert created["ok"]
    warnings = created.get("warnings") or []
    assert warnings and warnings[0]["code"] == "thread_brief_missing"
    assert set(warnings[0]["missing"]) == {"done_when", "materials"}
    thread_id = created["results"][0]["result"]["id"]

    fixed = json.loads(await tools.rhythm_update(event, operations=[{
        "type": "thread_update", "thread_id": thread_id,
        "done_when": "交付", "materials": "草稿位置",
    }]))
    assert fixed["ok"]
    assert not fixed.get("warnings")

    habit = json.loads(await tools.rhythm_update(event, operations=[{
        "type": "thread_add", "kind": "habit", "title": "每天散步",
        "dossier": "每天二十分钟", "next_step": "出门",
    }]))
    assert habit["ok"] and not habit.get("warnings")


@pytest.mark.asyncio
async def test_item_prompt_carries_brief_and_execution_excerpt(runtime):
    thread = await runtime.threads.add("persona-a", {
        "kind": "project", "title": "任务", "dossier": "档案" * 500,
        "done_when": "交付", "materials": "材料路径", "constraints": "不删改",
        "next_step": "下一步",
    })
    result = await add_plan(runtime, day(2), thread["id"])
    item = next(item for item in result["plan"]["blocks"][0]["items"] if item["title"] == "执行小项")
    prompt = await runtime.context_builder.item_prompt({
        "persona_id": "persona-a", "kind": "item", "item_id": item["id"], "run_id": "x"})
    body = json.loads(prompt.split("\n", 1)[1])
    assert body["current_item"]["done_when"] == "完成标准"
    assert body["current_item"]["materials"] == "材料路径"
    assert body["current_item"]["constraints"] == "边界"
    assert body["thread"]["done_when"] == "交付"
    assert body["thread"]["materials"] == "材料路径"
    assert body["thread"]["constraints"] == "不删改"
    assert len(body["thread"]["dossier"]) <= 801


@pytest.mark.asyncio
async def test_planning_context_includes_linked_threads_outside_top_n(runtime):
    target = await runtime.threads.add("persona-a", {
        "kind": "project", "title": "目标项目", "dossier": "目标档案",
        "done_when": "交付", "materials": "草稿", "next_step": "继续",
    })
    for index in range(8):
        await runtime.threads.add("persona-a", {
            "kind": "goal", "title": f"其他目标 {index}", "priority": 3,
            "dossier": "其他档案", "next_step": "下一步",
        })
    await add_plan(runtime, day(2), target["id"])
    prompt = await runtime.context_builder.planning_prompt({
        "persona_id": "persona-a", "kind": "planning", "date": day(2), "run_id": "x"})
    body = json.loads(prompt.split("\n", 1)[1])
    assert any(row["id"] == target["id"] for row in body.get("linked_threads", []))
    assert body["current_plan"]["blocks"][0]["items"][0]["done_when"] == "完成标准"


def test_fit_payload_marks_omitted_logs_and_truncated_dossier():
    payload = {"thread": {"dossier": "档案" * 400, "logs": [{"note": "旧打卡"}]}}
    trimmed = json.loads(ContextBuilder._fit_payload(payload, 80))
    thread = trimmed["thread"]
    assert thread.get("logs_omitted") is True
    assert thread.get("dossier_truncated") is True
    assert trimmed.get("truncated") is True

@pytest.mark.asyncio
async def test_rhythm_plan_and_append_item_accept_brief_fields(runtime):
    event = SimpleNamespace(_krd_runtime=runtime, messages=[])
    result = json.loads(await tools.rhythm_plan(event, plans=[{
        "date": day(2), "title": "任务日", "items": [
            {"title": "A", "at": "09:00", "target": "qq:dm:10001",
             "done_when": "交付 A", "materials": "路径 A", "constraints": "边界 A"},
            {"title": "B", "at": "10:00", "target": "qq:dm:10001",
             "done_when": "交付 B", "materials": "路径 B", "constraints": "边界 B"},
        ],
    }]))
    assert result["ok"], result
    plan = await runtime.plans.get_plan_by_date("persona-a", day(2))
    first = next(item for item in plan["blocks"][0]["items"] if item["title"] == "A")
    assert first["done_when"] == "交付 A" and first["materials"] == "路径 A"

    appended = json.loads(await tools.rhythm_update(event, operations=[{
        "type": "append_item", "plan_id": plan["id"], "block": "生活片段",
        "title": "C", "at": "11:00", "target": "qq:dm:10001",
        "done_when": "交付 C", "materials": "路径 C", "constraints": "边界 C",
    }]))
    assert appended["ok"], appended
    current = await runtime.plans.get_plan_by_date("persona-a", day(2))
    third = next(item for item in current["blocks"][0]["items"] if item["title"] == "C")
    assert third["done_when"] == "交付 C"
    assert third["materials"] == "路径 C"
    assert third["constraints"] == "边界 C"

@pytest.mark.asyncio
async def test_blank_brief_fields_normalize_to_empty(runtime):
    result = await runtime.plans.apply_plan("persona-a", {
        "date": day(2), "title": "空简报", "items": [{
            "title": "空字段", "at": "09:00", "target": "qq:dm:10001",
            "done_when": "   ", "materials": "\n", "constraints": " ",
        }],
    }, actor="user", expected_revision=0)
    item = result["plan"]["blocks"][0]["items"][0]
    assert item["done_when"] == item["materials"] == item["constraints"] == ""
    thread = await runtime.threads.add("persona-a", {
        "kind": "project", "title": "空目标", "dossier": "",
        "done_when": " ", "materials": "\n", "constraints": "  ", "next_step": "",
    })
    assert thread["done_when"] == thread["materials"] == thread["constraints"] == ""
