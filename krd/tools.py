from __future__ import annotations

from datetime import datetime, timedelta

from .context import EXPERIENCE_DIGEST_LIMIT
from .models import KRDError, compact_error
from .store import dumps
from .llm_format import prepare_llm_payload


def runtime_from_event(event):
    runtime = getattr(event, "_krd_runtime", None)
    if runtime is None:
        raise KRDError("runtime_unavailable", "KRD runtime is unavailable")
    return runtime


def error_result(exc: Exception) -> str:
    return dumps(compact_error(exc))

def host_tz(runtime):
    try:
        return getattr(runtime.ctx.get_timezone(), 'key', None)
    except Exception:
        return None


def _required(operation: dict, key: str, code: str, message: str) -> str:
    value = str(operation.get(key) or "").strip()
    if not value:
        raise KRDError(code, message, field=key)
    return value


def _item_patch(operation: dict) -> dict:
    patch = operation.get("patch")
    if patch is None or (isinstance(patch, dict) and not patch):
        patch = {key: value for key, value in operation.items() if key not in {"type", "item_id"}}
    if not isinstance(patch, dict):
        raise KRDError("invalid_patch", "update_item patch must be an object", field="patch")
    patch = dict(patch)
    if "session" in patch and "target" not in patch:
        patch["target"] = patch.pop("session")
    if "probability" in patch and "execution_probability" not in patch:
        patch["execution_probability"] = patch.pop("probability")
    if "schedule" not in patch:
        if "at" in patch:
            patch["schedule"] = {"type": "exact", "at": patch.pop("at")}
        elif "start" in patch or "end" in patch:
            if "start" not in patch or "end" not in patch:
                raise KRDError("invalid_time", "update_item start and end must be provided together")
            schedule = {"type": "window", "start": patch.pop("start"), "end": patch.pop("end")}
            for key in ("window_mode", "occurrences", "interval_minutes", "interval_seconds"):
                if key in patch:
                    schedule[key] = patch.pop(key)
            patch["schedule"] = schedule
    return patch


async def rhythm_plan(event, plan: dict | None = None, plans: list[dict] | None = None,
                      mode: str = "revise", reason: str = "",
                      title: str = "", overview: str = "", planned_appearance: str = "",
                      planned_mood: str = "", **kwargs) -> str:
    try:
        runtime = runtime_from_event(event)
        persona_id = await runtime.active_persona_id()
        cfg = await runtime.store.get_config(persona_id)
        metadata = runtime.context_builder.metadata(event)
        planning_meta = next((item for item in metadata if item.get("kind") == "planning"), None)
        warnings = []
        if planning_meta and runtime.threads is not None:
            settings = cfg.get("threads", {})
            if settings.get("enabled", True) and settings.get("empty_mode") == "require":
                try:
                    active_threads = await runtime.threads.active_count(persona_id)
                except Exception:
                    active_threads = 1
                empty_min = int(settings.get("empty_min", 1))
                if active_threads < empty_min:
                    raise KRDError(
                        "thread_seed_required",
                        f"目标层活动目标不足；本次规划要求至少 {empty_min} 条",
                        hint="先用 rhythm_update 的 thread_add 建立真实目标，再提交 rhythm_plan。")
        if planning_meta and runtime.threads is not None:
            try:
                missing = await runtime.threads.missing_for_run(planning_meta["run_id"])
            except Exception:
                missing = []
            if missing:
                settings = cfg.get("threads", {})
                # The run persisted its required ids. A later config toggle must
                # not silently waive a contract that the prompt still shows.
                if settings.get("response_mode", "reject") == "reject":
                    raise KRDError(
                        "thread_response_required",
                        "本次规划还没有回应目标/约定",
                        missing=missing,
                        hint="先调用 rhythm_update 的 thread_response；no_change 也合法。")
                warnings.append({"code": "thread_response_missing", "missing": missing})
        payloads = plans or ([plan] if plan else [])
        top_level = {"title": title, "overview": overview,
                     "planned_appearance": planned_appearance, "planned_mood": planned_mood}
        top_level = {key: str(value).strip() for key, value in top_level.items() if str(value or "").strip()}
        if top_level and isinstance(payloads, list) and all(isinstance(entry, dict) for entry in payloads):
            # Models often put the single-day narrative next to `plans` instead of
            # inside the plan entry. A top-level value has unambiguous ownership
            # only when one day is planned; per-plan values keep priority.
            if len(payloads) == 1:
                entry = dict(payloads[0])
                for key, value in top_level.items():
                    if not str(entry.get(key, "") or "").strip():
                        entry[key] = value
                payloads = [entry]
            else:
                warnings.append({
                    "code": "ignored_plan_meta",
                    "hint": "顶层 title/overview/planned_appearance/planned_mood 仅适用于单日计划；"
                            "多日计划请写进各自的 plans[] 条目。",
                })
        results = await runtime.plans.apply_many(
            persona_id, payloads, actor="bot", mode=mode, reason=reason,
            run_id=planning_meta["run_id"] if planning_meta else "")
        if planning_meta and runtime.threads is not None:
            try:
                advances = await runtime.store.all(
                    "SELECT thread_id FROM thread_responses WHERE run_id=? AND response='advance'",
                    (planning_meta["run_id"],))
                linked = {item.get("thread_id") for result in results
                          for block in result["plan"].get("blocks", [])
                          for item in block.get("items", [])}
                for row in advances:
                    if row["thread_id"] not in linked:
                        warnings.append({"code": "advance_without_item",
                                         "thread_id": row["thread_id"],
                                         "hint": "回应为 advance，但计划里没有关联该 thread_id 的小项。"})
            except Exception:
                pass
        for meta in metadata:
            if meta["kind"] in {"planning", "review"}:
                await runtime.store.execute(
                    "UPDATE planning_runs SET status='completed',finished_at=? WHERE id=?",
                    (__import__('time').time(), meta["run_id"]))
                if runtime.threads is not None:
                    try:
                        await runtime.threads.finalize_run(meta["run_id"])
                    except Exception:
                        pass
        silent = bool(results) and all(r.get("silent") for r in results)
        if not silent:
            await runtime.broadcast("plan_changed", {"persona_id": persona_id,
                                                     "days": [r["plan"]["date"] for r in results]})
        for result in results:
            warnings.extend(result.get("warnings") or [])

        def summary(plan: dict) -> tuple[int, list[str]]:
            active = [item for block in plan.get("blocks", [])
                      for item in block.get("items", [])
                      if item.get("state") not in {"deleted", "cancelled"}]
            titles = [str(item.get("title") or "")[:60] for item in active[:8]]
            return len(active), titles

        days = []
        for r in results:
            count, titles = summary(r["plan"])
            entry = {"plan_id": r["plan"]["id"], "date": r["plan"]["date"], "revision": r["revision"],
                     "diff": r["diff"], "change_units": r["change_units"],
                     "no_change": bool(r.get("no_change")),
                     "items": count, "titles": titles}
            if r.get("auto_converted"):
                entry["auto_converted"] = True
            days.append(entry)
        payload = {"ok": True, "days": days}
        converted = any(r.get("auto_converted") for r in results)
        unchanged = bool(results) and all(r.get("no_change") for r in results)
        first = results[0] if results else None
        revision = first["revision"] if first else 0
        count, titles = summary(first["plan"]) if first else (0, [])
        if len(results) > 1:
            count_text = f"{len(results)} 天"
        else:
            count_text = f"{count} 项" + ("：" + " / ".join(titles) if titles else "")
        if converted and unchanged:
            payload["no_change"] = True
            payload["already_effective"] = True
            payload["hint"] = (f"该日期已有计划，提交内容与现有计划一致，已确认生效（第 {revision} 版，{count_text}）。"
                               "下次修改已有计划时请用 mode=revise 并带 expected_revision，mode=create 只用于新建。"
                               "完整内容可用 rhythm_view 查看。")
        elif converted:
            payload["hint"] = (f"该日期已有计划，已自动按「修订」处理并生效，现为第 {revision} 版（{count_text}）。"
                               "下次修改已有计划时请用 mode=revise 并带 expected_revision，mode=create 只用于新建。"
                               "完整内容可用 rhythm_view 查看。")
        elif unchanged:
            payload["no_change"] = True
            payload["already_effective"] = True
            payload["hint"] = (f"提交内容与当前计划一致，已记录为第 {revision} 版（{count_text}，无实际变化）。"
                               "计划已经是这个状态，不需要再次提交。完整内容可用 rhythm_view 查看。")
        else:
            payload["hint"] = f"已生效，现为第 {revision} 版（{count_text}）。"
        if warnings:
            payload["warnings"] = warnings
        tz_name = runtime.plans.policy.timezone_name(cfg)
        host = host_tz(runtime)
        if host != tz_name:
            payload["timezone"] = tz_name
        return dumps(prepare_llm_payload(payload, tz_name, host, drop=("source",)))
    except Exception as exc:
        return error_result(exc)

async def rhythm_update(event, operations: list[dict], reason: str = "", **kwargs) -> str:
    try:
        runtime = runtime_from_event(event)
        persona_id = await runtime.active_persona_id()
        if not isinstance(operations, list) or not operations or len(operations) > 50:
            raise KRDError("invalid_operations", "Provide 1–50 operations")
        metadata = runtime.context_builder.metadata(event)
        planning_meta = next((item for item in metadata if item.get("kind") == "planning"), None)
        item_meta = next((item for item in metadata if item.get("kind") == "item"), None)
        run_id = planning_meta["run_id"] if planning_meta else ""
        cfg = await runtime.store.get_config(persona_id)
        threads_enabled = bool(cfg.get("threads", {}).get("enabled", True))
        results = []
        thread_responses = []
        changed_plan_ids = set()
        deleted_plan_ids = set()
        brief_thread_ids = set()
        async with runtime.store.transaction():
            for operation in operations:
                if not isinstance(operation, dict):
                    raise KRDError("invalid_operation", "Each operation must be an object")
                kind = operation.get("type")
                if kind in {"thread_add", "thread_touch", "thread_update", "thread_close",
                            "thread_response", "thread_delete"} and runtime.threads is None:
                    raise KRDError("runtime_unavailable", "Thread service is unavailable")
                if kind in {"thread_add", "thread_touch", "thread_update", "thread_close",
                            "thread_delete"} and not threads_enabled:
                    raise KRDError("threads_disabled", "Threads are disabled for this persona")
                if kind == "day_state":
                    day = operation.get("date") or await runtime.plans.current_date(persona_id)
                    patch = operation.get("patch")
                    if patch is not None and not isinstance(patch, dict):
                        raise KRDError("invalid_day_state", "day_state patch must be an object", field="patch")
                    if not patch:
                        aliases = {
                            "appearance": "current_appearance", "mood": "current_mood",
                            "location": "current_location", "activity": "current_activity",
                            "note": "current_note",
                        }
                        patch = {}
                        for key, value in operation.items():
                            target = aliases.get(key, key)
                            if target.startswith("current_"):
                                patch[target] = value
                    if not patch:
                        raise KRDError(
                            "invalid_day_state", "day_state needs patch or current_* fields",
                            hint="use current_appearance/current_mood/current_location/current_activity/current_note")
                    result = await runtime.plans.set_day_state(persona_id, day, patch, "bot", reason)
                elif kind == "record_experience":
                    content = operation.get("content")
                    if not str(content or "").strip():
                        content = operation.get("note") or operation.get("text") or ""
                    item_id = str(operation.get("item_id") or "").strip()
                    if not item_id and item_meta:
                        item_id = str(item_meta.get("item_id") or "")
                    result = await runtime.plans.record_experience(
                        persona_id, operation.get("date") or None, str(content),
                        kind=operation.get("kind", "note"), item_id=item_id)
                elif kind == "update_item":
                    item_id = _required(operation, "item_id", "item_required", "item_id is required for update_item")
                    patch = _item_patch(operation)
                    result = await runtime.plans.update_item(persona_id, item_id, patch, actor="bot", reason=reason)
                    changed_plan_ids.add(result["plan"]["id"])
                elif kind == "append_item":
                    plan_id = str(operation.get("plan_id") or "").strip()
                    if not plan_id:
                        day = str(operation.get("date") or "").strip()
                        if not day:
                            raise KRDError("plan_required", "append_item needs plan_id or date")
                        plan = await runtime.plans.get_plan_by_date(persona_id, day)
                        if plan is None:
                            raise KRDError("plan_not_found", f"No plan on {day}", date=day,
                                           hint="append_item 需要已有计划；先创建或选定日期。")
                        plan_id = plan["id"]
                    block_title = str(operation.get("block_title") or operation.get("block") or "生活片段")
                    raw_item = operation.get("item")
                    if not isinstance(raw_item, dict) or not raw_item:
                        keys = ("title", "intent", "instruction", "done_when", "materials", "constraints",
                                "schedule", "at", "start", "end", "occurrences", "window_mode",
                                "interval_minutes", "interval_seconds", "session", "target", "interaction",
                                "probability", "execution_probability", "category", "thread_id")
                        raw_item = {key: operation[key] for key in keys if key in operation}
                    if not raw_item:
                        raise KRDError("item_required", "append_item needs item or flat item fields")
                    schedule = raw_item.get("schedule")
                    if schedule is not None:
                        if not isinstance(schedule, dict):
                            raise KRDError("invalid_schedule", "append_item schedule must be an object")
                        schedule_type = schedule.get("type", "exact")
                        if schedule_type == "exact" and not schedule.get("at"):
                            raise KRDError("invalid_time", "append_item exact schedule needs at", field="at")
                        if schedule_type == "window" and not (schedule.get("start") and schedule.get("end")):
                            raise KRDError("invalid_time", "append_item window schedule needs start and end", field="start")
                    elif not ("at" in raw_item or ("start" in raw_item and "end" in raw_item)):
                        raise KRDError("invalid_time", "append_item needs at or start+end", field="schedule")
                    result = await runtime.plans.append_item(
                        persona_id, plan_id, block_title, raw_item, actor="bot", reason=reason)
                elif kind == "delete_item":
                    item_id = _required(operation, "item_id", "item_required", "item_id is required for delete_item")
                    result = await runtime.plans.delete_item(persona_id, item_id, actor="bot", reason=reason)
                    deleted_plan_ids.add(result["plan"]["id"])
                elif kind == "delete_block":
                    block_id = _required(operation, "block_id", "block_required", "block_id is required for delete_block")
                    result = await runtime.plans.delete_block(persona_id, block_id, actor="bot", reason=reason)
                    deleted_plan_ids.add(result["plan"]["id"])
                elif kind == "thread_add":
                    result = await runtime.threads.add(persona_id, operation, actor="bot")
                elif kind == "thread_touch":
                    thread_id = _required(operation, "thread_id", "thread_required", "thread_id is required for thread_touch")
                    note = operation.get("note")
                    if not str(note or "").strip():
                        note = operation.get("reason") or operation.get("content") or ""
                    result = await runtime.threads.touch(
                        persona_id, thread_id, str(note),
                        next_step=operation.get("next_step"), item_id=operation.get("item_id", ""), actor="bot")
                elif kind == "thread_update":
                    thread_id = _required(operation, "thread_id", "thread_required", "thread_id is required for thread_update")
                    patch = operation.get("patch")
                    if patch is None or (isinstance(patch, dict) and not patch):
                        patch = {key: value for key, value in operation.items() if key not in {"type", "thread_id", "note"}}
                    if not isinstance(patch, dict):
                        raise KRDError("invalid_patch", "thread_update patch must be an object", field="patch")
                    result = await runtime.threads.update(
                        persona_id, thread_id, patch, actor="bot", note=str(operation.get("note", "")))
                elif kind == "thread_close":
                    thread_id = _required(operation, "thread_id", "thread_required", "thread_id is required for thread_close")
                    note = operation.get("note")
                    if not str(note or "").strip():
                        note = operation.get("reason") or operation.get("content") or ""
                    result = await runtime.threads.close(
                        persona_id, thread_id, str(operation.get("status", "done")),
                        str(note), actor="bot", run_id=run_id)
                elif kind == "thread_response":
                    thread_responses.append(operation)
                    continue
                elif kind == "thread_delete":
                    raise KRDError("permission_denied", "Threads can only be deleted by the user")
                elif kind == "delete_day":
                    raise KRDError("permission_denied", "Whole-day deletion is a user-only action")
                else:
                    raise KRDError("invalid_operation", f"Unknown operation type: {kind}")
                results.append({"type": kind, "result": result})
                if kind in {"thread_add", "thread_update"} and isinstance(result, dict) and result.get("id"):
                    brief_thread_ids.add(str(result["id"]))
            if thread_responses:
                if runtime.threads is None:
                    raise KRDError("runtime_unavailable", "Thread service is unavailable")
                if not run_id:
                    raise KRDError("thread_response_outside_planning",
                                   "thread_response is only available during a planning run")
                response_result = await runtime.threads.record_responses(
                    persona_id, run_id, thread_responses, actor="bot")
                results.append({"type": "thread_response", "result": response_result})
        for plan_id in changed_plan_ids - deleted_plan_ids:
            await runtime.scheduler.check_all_triggered(plan_id)
        runtime.scheduler.wake()
        await runtime.broadcast("data_changed", {"persona_id": persona_id, "source": "rhythm_update"})
        cfg = await runtime.store.get_config(persona_id)
        tz_name = runtime.plans.policy.timezone_name(cfg)
        host = host_tz(runtime)
        warnings = []
        if brief_thread_ids and runtime.threads is not None:
            for identifier in sorted(brief_thread_ids):
                row = await runtime.store.one(
                    "SELECT * FROM threads WHERE id=? AND persona_id=?", (identifier, persona_id))
                if row:
                    warnings.extend(runtime.threads.brief_warnings(row))
        payload = {"ok": True, "results": results}
        if warnings:
            payload["warnings"] = warnings
        if host != tz_name:
            payload["timezone"] = tz_name
        return dumps(prepare_llm_payload(payload, tz_name, host, drop=("source",)))
    except Exception as exc:
        return error_result(exc)

async def rhythm_view(event, scope: str = "current", date: str = "", start: str = "", end: str = "",
                      plan_id: str = "", item_id: str = "", thread_id: str = "", status: str = "",
                      kind: str = "", limit: int = 20, **kwargs) -> str:
    try:
        runtime = runtime_from_event(event)
        persona_id = await runtime.active_persona_id()
        plans_service = runtime.plans
        today = date or await plans_service.current_date(persona_id)
        try:
            limit = max(1, min(100, int(limit)))
        except (TypeError, ValueError) as exc:
            raise KRDError("invalid_limit", "limit must be an integer") from exc
        if scope == "calendar":
            end = end or date or today
            start = start or end
            result = await runtime.calendar.range(start, end, allow_network=False)
        elif scope in {"current", "today"}:
            result = {"date": today, "day_state": await plans_service.day_state(persona_id, today),
                      "plan": await plans_service.get_plan_by_date(persona_id, today),
                      "recent_changes": await plans_service.recent_changes(persona_id, today, 2, meaningful_only=True),
                      "experiences": await runtime.context_builder.experience_digest(
                          persona_id, today, limit=min(limit, EXPERIENCE_DIGEST_LIMIT))}
        elif scope == "block":
            if not item_id:
                raise KRDError("item_required", "item_id is required for block view")
            item_id = await runtime.plans.resolve_item_id(persona_id, item_id)
            row = await runtime.store.one("SELECT plan_id,block_id FROM items WHERE id=?", (item_id,))
            if not row:
                raise KRDError("not_found", "Item not found")
            plan = await plans_service.get_plan(row["plan_id"], persona_id)
            if plan is None:
                raise KRDError("not_found", "Item not found in the active persona")
            result = next((block for block in plan["blocks"] if block["id"] == row["block_id"]), None)
        elif scope == "day":
            plan = await plans_service.get_plan_by_date(persona_id, today)
            result = ({**plan, "recent_changes": await plans_service.recent_changes(persona_id, today, 3, meaningful_only=True)}
                      if plan else {"plan": None, "recent_changes": await plans_service.recent_changes(persona_id, today, 3, meaningful_only=True)})
            result["experiences"] = await runtime.context_builder.experience_digest(
                persona_id, today, limit=min(limit, EXPERIENCE_DIGEST_LIMIT))
        elif scope in {"range", "history"}:
            config = await runtime.store.get_config(persona_id)
            end = end or (datetime.fromisoformat(today) - timedelta(days=1)).date().isoformat()
            start = start or (datetime.fromisoformat(end) - timedelta(days=config["history_days"] - 1)).date().isoformat()
            result = await plans_service.list_plans(persona_id, start, end)
        elif scope == "diff":
            if not plan_id:
                raise KRDError("plan_required", "plan_id is required for diff view")
            result = await plans_service.revisions(plan_id, limit, persona_id)
        elif scope == "quota":
            config = await runtime.store.get_config(persona_id)
            row = await runtime.store.one(
                "SELECT COALESCE(SUM(m.units),0) AS used FROM mutations m JOIN plans p ON p.id=m.plan_id "
                "WHERE m.actor='bot' AND p.persona_id=? AND m.created_at>=?",
                (persona_id, __import__('time').time() - config["modify_window_seconds"]))
            result = {"used": row["used"], "limit": config["max_change_units"], "window_seconds": config["modify_window_seconds"]}
        elif scope == "experiences":
            if item_id:
                item_id = await plans_service.resolve_item_id(persona_id, item_id)
            result = await plans_service.experiences(persona_id, date or None, item_id, limit)
        elif scope == "threads":
            if runtime.threads is None:
                raise KRDError("runtime_unavailable", "Thread service is unavailable")
            result = await runtime.threads.list(
                persona_id, status=status, kind=kind, limit=limit,
                include_deleted=status == "deleted")
        elif scope == "thread":
            if runtime.threads is None:
                raise KRDError("runtime_unavailable", "Thread service is unavailable")
            if not thread_id:
                raise KRDError("thread_required", "thread_id is required for thread view")
            result = await runtime.threads.get(persona_id, thread_id)
            if result is None:
                raise KRDError("thread_not_found", "Thread not found")
        else:
            raise KRDError("invalid_scope", f"Unknown view scope: {scope}")
        cfg = await runtime.store.get_config(persona_id)
        tz_name = runtime.plans.policy.timezone_name(cfg)
        host = host_tz(runtime)
        payload = {"ok": True, "scope": scope, "result": result}
        if host != tz_name:
            payload["timezone"] = tz_name
        return dumps(prepare_llm_payload(payload, tz_name, host, drop=("source",)))
    except Exception as exc:
        return error_result(exc)
