"""面向 macOS 原生 App 与外部客户端的 JSON API（/api/v1/*）。

- 与 Web 模式共享同一本地后端、数据库、任务文件、日历桥接与复盘调度状态。
- 鉴权接受 `Authorization: Bearer <access_key>` 或现有 Web 会话 Cookie；
  未鉴权一律返回 HTTP 401 JSON（不做 HTML 重定向）。
- 仅 `/api/v1/health` 免鉴权，用于 App 启动探测后台存活。
"""

from __future__ import annotations

import asyncio
import secrets
import threading
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from . import __version__
from .blog import list_posts, read_post
from .config import Settings
from .db import log_event
from .eink import load_state as load_eink_state
from .eink import state_path as eink_state_path
from .eink import sync_eink
from .imap import ImapMailSource, inline_cid_images, mark_seen
from .knowledge import KnowledgeIndex, display_path
from .macos_calendar import (
    _DELETE_INTENT_RE,
    _UPDATE_INTENT_RE,
    CalendarError,
    ParsedCalendarAction,
    add_parsed_event,
    apply_calendar_action,
    list_candidate_events,
    parse_natural_calendar_action,
    parse_natural_schedule,
)
from .mail import IMPORTANCE_BY_CATEGORY, MailRepository, RuleClassifier
from .models import (
    CATEGORY_LABELS,
    NOTIFY_BY_CATEGORY,
    Category,
    Classification,
    MailMessage,
    Notify,
)
from .ports import CalendarStore, Llm
from .reminders import acknowledge
from .reminders import panel as reminder_panel
from .reminders import plan as reminder_plan
from .tasks import (
    DEFAULT_MINUTES,
    Task,
    read_tasks,
    replace_tasks,
    write_tasks,
)
from .tasks import reset as task_reset
from .tasks import start as task_start
from .tasks import start_overtime as task_overtime
from .tasks import stop as task_stop
from .tasks import toggle as task_toggle
from .traffic import fmt_bytes, load_traffic_report, sync_all_remote_traffic
from .weather import fetch_weather


@dataclass
class ApiV1Deps:
    settings: Settings
    session_of: Callable[[Request], dict[str, Any] | None]
    open_conn: Callable[[], Any]
    mail_repo: Callable[[Any], MailRepository]
    index_of: Callable[[Any], KnowledgeIndex]
    classifier: Callable[[], RuleClassifier]
    calendar_backend: Callable[[], CalendarStore]
    calendar_llm_backend: Callable[[], Llm | None]
    calendar_state: Callable[[date | None], dict[str, Any]]
    task_file: Callable[[], tuple[str, Path]]
    task_state: Callable[[], tuple[list[dict[str, Any]], str]]
    mutate_task: Callable[..., None]
    today_label: Callable[[], tuple[str, str]]
    review_summary: Callable[[str], str]
    render_markdown: Callable[[str], str]
    greeting_payload: Callable[[], dict[str, Any]]
    review_state: dict[str, Any]
    review_lock: threading.Lock
    start_review_worker: Callable[[], None]


def _category_or_none(raw: str) -> Category | None:
    try:
        return Category(raw)
    except ValueError:
        return None


def _clip(text: str, limit: int = 140) -> str:
    compact = " ".join((text or "").split())
    return compact if len(compact) <= limit else compact[: limit - 1].rstrip() + "…"


def _serialize_mail(message: MailMessage) -> dict[str, Any]:
    return {
        "id": message.id,
        "message_id": message.message_id,
        "subject": message.subject,
        "sender": message.sender,
        "recipients": list(message.recipients),
        "sent_at": message.sent_at.isoformat() if message.sent_at else "",
        "importance": message.importance.value,
        "category": message.category.value,
        "category_label": CATEGORY_LABELS.get(message.category, message.category.value),
        "notify": message.notify.value,
        "unread": message.unread,
        "tags": list(message.tags),
        "thread_key": message.thread_key,
        "classification_reason": message.classification_reason,
        "snippet": _clip(message.body_text, 140),
    }


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
    except Exception:  # noqa: BLE001 - 非法 JSON 统一返回 400
        return {}
    return data if isinstance(data, dict) else {}


def mount_api_v1(app: FastAPI, deps: ApiV1Deps) -> None:
    """将 /api/v1/* 原生客户端 JSON 接口注册到 FastAPI 应用上。"""
    settings = deps.settings

    def require_api_auth(request: Request) -> dict[str, Any]:
        session = deps.session_of(request)
        if session:
            return session
        header = request.headers.get("authorization", "")
        if header.lower().startswith("bearer "):
            candidate = header.split(" ", 1)[1].strip()
            if settings.access_key and secrets.compare_digest(candidate, settings.access_key):
                return {"user": "me", "api": True}
        raise HTTPException(status_code=401, detail="unauthorized")

    def _tasks_payload() -> dict[str, Any]:
        today_iso, today_label = deps.today_label()
        views, _ = deps.task_state()
        running = next((view for view in views if view["running"]), None)
        return {
            "ok": True,
            "day": today_iso,
            "day_label": today_label,
            "tasks": views,
            "running": running,
            "count": len(views),
            "done_count": sum(1 for item in views if item["done"]),
        }

    # ---- 健康探针（免认证） ----
    @app.get("/api/v1/health")
    async def v1_health() -> JSONResponse:
        return JSONResponse(
            {
                "ok": True,
                "app": "your-assistant",
                "version": __version__,
                "timezone": settings.timezone,
                "port": settings.port,
                "mail_configured": settings.mail_configured,
                "calendar_enabled": settings.calendar_enabled,
                "eink_enabled": settings.eink_enabled,
            }
        )

    # ---- 概览（App 启动 / 轮询 / 菜单栏） ----
    @app.get("/api/v1/bootstrap")
    async def v1_bootstrap(request: Request) -> JSONResponse:
        require_api_auth(request)
        today_iso, today_label = deps.today_label()
        views, _ = deps.task_state()
        running = next((view for view in views if view["running"]), None)

        connection = deps.open_conn()
        try:
            repo = deps.mail_repo(connection)
            counts = repo.counts()
            tz = ZoneInfo(settings.timezone)
            now = datetime.now(tz)
            recent = repo.list_recent(limit=200)
            today_mails = [
                msg
                for msg in recent
                if msg.sent_at and msg.sent_at.astimezone(tz).date() == now.date()
            ]
            reminder_plan(connection)
            reminders = [
                {
                    "mail_id": item.mail_id,
                    "subject": item.subject,
                    "sender": item.sender,
                    "category": item.category.value,
                    "category_label": CATEGORY_LABELS.get(item.category, item.category.value),
                    "notify": item.notify.value,
                    "seq": item.seq,
                    "scheduled_at": item.scheduled_at.isoformat(),
                }
                for item in reminder_panel(connection, limit=12)
            ]
        finally:
            connection.close()

        review_path = settings.vault_dir / "reviews" / f"{today_iso}.md"
        review_summary = (
            deps.review_summary(review_path.read_text(encoding="utf-8"))
            if review_path.is_file()
            else ""
        )
        with deps.review_lock:
            review_status = dict(deps.review_state)

        weather = None
        if request.query_params.get("weather", "1") != "0":
            weather = await asyncio.to_thread(fetch_weather)

        return JSONResponse(
            {
                "ok": True,
                "today_iso": today_iso,
                "today_label": today_label,
                "greeting": deps.greeting_payload(),
                "weather": weather,
                "tasks": views,
                "running_task": running,
                "mail_counts": {
                    **counts,
                    "today": len(today_mails),
                },
                "reminders": reminders,
                "review": {
                    **review_status,
                    "summary": review_summary,
                    "exists": review_path.is_file(),
                },
                "capabilities": {
                    "mail_configured": settings.mail_configured,
                    "calendar_enabled": settings.calendar_enabled,
                    "eink_enabled": settings.eink_enabled,
                },
                "web_url": f"http://127.0.0.1:{settings.port}",
            }
        )

    # ---- 任务与番茄钟 ----
    @app.get("/api/v1/tasks")
    async def v1_tasks_list(request: Request) -> JSONResponse:
        require_api_auth(request)
        return JSONResponse(_tasks_payload())

    @app.post("/api/v1/tasks/add")
    async def v1_tasks_add(request: Request) -> JSONResponse:
        require_api_auth(request)
        body = await _json_body(request)
        title = str(body.get("title", "")).strip()
        if not title:
            return JSONResponse({"ok": False, "error": "任务标题不能为空"}, status_code=400)
        raw_minutes = body.get("minutes", DEFAULT_MINUTES)
        try:
            minutes = max(1, min(180, int(raw_minutes)))
        except (TypeError, ValueError):
            minutes = DEFAULT_MINUTES
        start_now = bool(body.get("start", False))

        today_iso, path = deps.task_file()
        data = read_tasks(path, today_iso)
        existing_index = next(
            (idx for idx, item in enumerate(data.tasks) if item.title == title),
            None,
        )
        if existing_index is None:
            data.tasks.append(Task(title=title, minutes=minutes))
            existing_index = len(data.tasks) - 1
        else:
            data.tasks[existing_index].minutes = minutes

        if start_now:
            now = datetime.now(ZoneInfo(settings.timezone))
            for idx, item in enumerate(data.tasks):
                if idx != existing_index and item.started_at:
                    task_stop(item, now)
            task_start(data.tasks[existing_index], now)

        write_tasks(path, data)
        return JSONResponse(_tasks_payload())

    @app.post("/api/v1/tasks/save")
    async def v1_tasks_save(request: Request) -> JSONResponse:
        require_api_auth(request)
        body = await _json_body(request)
        raw_items = body.get("items")
        if not isinstance(raw_items, list):
            return JSONResponse({"ok": False, "error": "items 必须为数组"}, status_code=400)
        items: list[tuple[str, int]] = []
        for entry in raw_items:
            if not isinstance(entry, dict):
                continue
            title = str(entry.get("title", "")).strip()
            raw_minutes = entry.get("minutes", DEFAULT_MINUTES)
            try:
                minutes = int(raw_minutes)
            except (TypeError, ValueError):
                minutes = DEFAULT_MINUTES
            items.append((title, minutes))
        today_iso, path = deps.task_file()
        data = read_tasks(path, today_iso)
        replace_tasks(data, items)
        write_tasks(path, data)
        return JSONResponse(_tasks_payload())

    @app.post("/api/v1/tasks/{index}/start")
    async def v1_tasks_start(request: Request, index: int) -> JSONResponse:
        require_api_auth(request)
        now = datetime.now(ZoneInfo(settings.timezone))
        deps.mutate_task(index, lambda task: task_start(task, now), exclusive=True)
        return JSONResponse(_tasks_payload())

    @app.post("/api/v1/tasks/{index}/overtime")
    async def v1_tasks_overtime(request: Request, index: int) -> JSONResponse:
        require_api_auth(request)
        now = datetime.now(ZoneInfo(settings.timezone))
        deps.mutate_task(index, lambda task: task_overtime(task, now), exclusive=True)
        return JSONResponse(_tasks_payload())

    @app.post("/api/v1/tasks/{index}/stop")
    async def v1_tasks_stop(request: Request, index: int) -> JSONResponse:
        require_api_auth(request)
        now = datetime.now(ZoneInfo(settings.timezone))
        deps.mutate_task(index, lambda task: task_stop(task, now))
        return JSONResponse(_tasks_payload())

    @app.post("/api/v1/tasks/{index}/reset")
    async def v1_tasks_reset(request: Request, index: int) -> JSONResponse:
        require_api_auth(request)
        deps.mutate_task(index, task_reset)
        return JSONResponse(_tasks_payload())

    @app.post("/api/v1/tasks/{index}/toggle")
    async def v1_tasks_toggle(request: Request, index: int) -> JSONResponse:
        require_api_auth(request)
        now = datetime.now(ZoneInfo(settings.timezone))
        deps.mutate_task(index, lambda task: task_toggle(task, now))
        return JSONResponse(_tasks_payload())

    @app.delete("/api/v1/tasks/{index}")
    async def v1_tasks_delete(request: Request, index: int) -> JSONResponse:
        require_api_auth(request)
        today_iso, path = deps.task_file()
        data = read_tasks(path, today_iso)
        if 0 <= index < len(data.tasks):
            data.tasks.pop(index)
            write_tasks(path, data)
        return JSONResponse(_tasks_payload())

    # ---- 日历（macOS EventKit） ----
    @app.get("/api/v1/calendar")
    async def v1_calendar(request: Request) -> JSONResponse:
        require_api_auth(request)
        raw_day = request.query_params.get("date", "").strip()
        selected: date | None = None
        if raw_day:
            try:
                selected = date.fromisoformat(raw_day)
            except ValueError:
                return JSONResponse(
                    {"ok": False, "error": "日期格式须为 YYYY-MM-DD"}, status_code=400
                )
        state = await asyncio.to_thread(deps.calendar_state, selected)

        # 以当前选中日（默认今天）为中心生成 7 天条：前后各 3 天，确保当天始终居中
        wd_short = ("一", "二", "三", "四", "五", "六", "日")
        selected_dt = date.fromisoformat(state["selected_iso"])
        today_iso = state["today_iso"]
        month_lookup: dict[str, dict[str, Any]] = {}
        for week in state.get("month_weeks") or []:
            for cell in week:
                iso = cell.get("iso")
                if iso:
                    month_lookup[iso] = cell
        centered_week: list[dict[str, Any]] = []
        for offset in range(-3, 4):
            d = selected_dt + timedelta(days=offset)
            iso = d.isoformat()
            cached = month_lookup.get(iso)
            centered_week.append(
                {
                    "iso": iso,
                    "day": d.day,
                    "wd": wd_short[d.weekday()],
                    "is_today": iso == today_iso,
                    "is_selected": offset == 0,
                    "count": int(cached.get("count", 0)) if cached else 0,
                }
            )

        return JSONResponse(
            {
                "ok": True,
                "enabled": state["enabled"],
                "error": state["error"],
                "calendar_name": state["calendar_name"],
                "today_iso": state["today_iso"],
                "selected_iso": state["selected_iso"],
                "selected_label": state["selected_label"],
                "is_today": state["is_today"],
                "prev_day": state["prev_day"],
                "next_day": state["next_day"],
                "week_days": centered_week,
                "all_day_events": state["all_day_events"],
                "timed_events": state["timed_events"],
                "total_count": state["total_count"],
            }
        )

    @app.post("/api/v1/calendar/parse")
    async def v1_calendar_parse(request: Request) -> JSONResponse:
        require_api_auth(request)
        body = await _json_body(request)
        raw_text = str(body.get("text", "")).strip()
        if not raw_text:
            return JSONResponse({"ok": False, "error": "请输入日程内容"}, status_code=400)
        if not settings.calendar_enabled:
            return JSONResponse({"ok": False, "error": "未启用 macOS 日历"}, status_code=400)
        now = datetime.now(ZoneInfo(settings.timezone))
        raw_selected = str(body.get("selected_date", "")).strip()
        selected_day: date | None = None
        if raw_selected:
            try:
                selected_day = date.fromisoformat(raw_selected)
            except ValueError:
                selected_day = None
        try:
            needs_candidates = bool(
                _DELETE_INTENT_RE.search(raw_text) or _UPDATE_INTENT_RE.search(raw_text)
            )
            candidates = (
                await asyncio.to_thread(
                    list_candidate_events,
                    settings,
                    now,
                    store=deps.calendar_backend(),
                )
                if needs_candidates
                else []
            )
            action = await asyncio.to_thread(
                parse_natural_calendar_action,
                raw_text,
                reference_now=now,
                selected_day=selected_day,
                existing_events=candidates,
                llm=deps.calendar_llm_backend(),
            )
        except ValueError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        except CalendarError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=502)
        return JSONResponse({"ok": True, "parsed": action.to_dict()})

    @app.post("/api/v1/calendar/apply")
    async def v1_calendar_apply(request: Request) -> JSONResponse:
        require_api_auth(request)
        if not settings.calendar_enabled:
            return JSONResponse({"ok": False, "error": "未启用 macOS 日历"}, status_code=400)
        body = await _json_body(request)
        action_kind = str(body.get("action") or body.get("op") or "add").strip().lower()
        if action_kind not in {"add", "update", "delete"}:
            return JSONResponse({"ok": False, "error": "无效的日历操作"}, status_code=400)
        try:
            day_str = str(body.get("date", "")).strip()
            target_date_str = str(body.get("target_date", "")).strip()
            target_day = date.fromisoformat(target_date_str) if target_date_str else None
            day = date.fromisoformat(day_str) if day_str else (target_day or date.today())
            title = str(body.get("title", "")).strip()
            target_title = str(body.get("target_title", "")).strip()
            if action_kind in {"add", "update"} and not title:
                raise ValueError("日程标题不能为空")
            all_day = bool(body.get("all_day", False))
            start_time = "" if all_day else str(body.get("start_time", "")).strip()
            end_time = "" if all_day else str(body.get("end_time", "")).strip()
            location = str(body.get("location", "")).strip()
            act = ParsedCalendarAction(
                action=action_kind,
                day=day,
                title=title or target_title,
                start_time=start_time,
                end_time=end_time,
                all_day=all_day or not start_time,
                location=location,
                event_id=str(body.get("event_id", "")).strip(),
                target_day=target_day,
                target_title=target_title,
                target_time_label=str(body.get("target_time_label", "")).strip(),
                target_calendar=str(body.get("target_calendar", "")).strip(),
            )
            result = await asyncio.to_thread(
                apply_calendar_action,
                settings,
                act,
                store=deps.calendar_backend(),
            )
        except ValueError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        except CalendarError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=502)

        view_day = act.day if action_kind != "delete" else (act.target_day or act.day)
        state = await asyncio.to_thread(deps.calendar_state, view_day)
        return JSONResponse(
            {
                "ok": True,
                "result": result,
                "selected_iso": state["selected_iso"],
                "all_day_events": state["all_day_events"],
                "timed_events": state["timed_events"],
            }
        )

    @app.post("/api/v1/calendar/quick-add")
    async def v1_calendar_quick_add(request: Request) -> JSONResponse:
        require_api_auth(request)
        if not settings.calendar_enabled:
            return JSONResponse({"ok": False, "error": "未启用 macOS 日历"}, status_code=400)
        body = await _json_body(request)
        raw_text = str(body.get("text", "")).strip()
        if not raw_text:
            return JSONResponse({"ok": False, "error": "请输入日程内容"}, status_code=400)
        now = datetime.now(ZoneInfo(settings.timezone))
        try:
            parsed = await asyncio.to_thread(
                parse_natural_schedule,
                raw_text,
                reference_now=now,
                llm=deps.calendar_llm_backend(),
            )
            saved = await asyncio.to_thread(
                add_parsed_event,
                settings,
                parsed,
                store=deps.calendar_backend(),
            )
        except ValueError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        except CalendarError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=502)
        return JSONResponse(
            {
                "ok": True,
                "parsed": parsed.to_dict(),
                "event": {
                    "id": saved.id,
                    "title": saved.title,
                    "date": parsed.day.isoformat(),
                    "all_day": saved.all_day,
                    "calendar": saved.calendar,
                    "location": saved.location,
                },
            }
        )

    # ---- 邮件与提醒 ----
    @app.get("/api/v1/mails")
    async def v1_mails_list(request: Request) -> JSONResponse:
        require_api_auth(request)
        unread_only = request.query_params.get("view", "unread") != "all"
        category_raw = request.query_params.get("category", "").strip()
        query = request.query_params.get("q", "").strip()
        try:
            limit = max(1, min(200, int(request.query_params.get("limit", "100"))))
        except ValueError:
            limit = 100

        connection = deps.open_conn()
        try:
            repo = deps.mail_repo(connection)
            messages = repo.list_filtered(
                unread_only=unread_only,
                category=_category_or_none(category_raw),
                query=query,
                limit=limit,
            )
            counts = repo.counts()
            all_unread = repo.list_unread(limit=300)
            cat_counts = Counter(msg.category for msg in all_unread)
        finally:
            connection.close()

        categories = [
            {
                "value": cat.value,
                "label": CATEGORY_LABELS[cat],
                "unread_count": cat_counts.get(cat, 0),
            }
            for cat in Category
        ]
        return JSONResponse(
            {
                "ok": True,
                "counts": counts,
                "categories": categories,
                "messages": [_serialize_mail(msg) for msg in messages],
            }
        )

    @app.get("/api/v1/mails/{message_id}")
    async def v1_mail_detail(request: Request, message_id: int) -> JSONResponse:
        require_api_auth(request)
        mark_read = request.query_params.get("mark_read", "1") != "0"
        connection = deps.open_conn()
        try:
            repo = deps.mail_repo(connection)
            message = repo.get(message_id)
            if not message:
                return JSONResponse({"ok": False, "error": "邮件不存在"}, status_code=404)
            if mark_read and message.unread:
                acknowledge(connection, message_id)
                if settings.mark_seen_remote and message.uid:
                    threading.Thread(
                        target=mark_seen, args=(settings, message.uid), daemon=True
                    ).start()
                message = repo.get(message_id) or message
            thread = repo.thread(message.thread_key, limit=40)
        finally:
            connection.close()

        body_html = (
            inline_cid_images(message.body_html, message.raw_path) if message.body_html else ""
        )
        return JSONResponse(
            {
                "ok": True,
                "message": {
                    **_serialize_mail(message),
                    "body_text": message.body_text,
                    "body_html": body_html,
                },
                "thread": [_serialize_mail(item) for item in thread],
                "available_categories": [
                    {"value": cat.value, "label": CATEGORY_LABELS[cat]} for cat in Category
                ],
            }
        )

    @app.post("/api/v1/mails/{message_id}/ack")
    async def v1_mail_ack(request: Request, message_id: int) -> JSONResponse:
        require_api_auth(request)
        connection = deps.open_conn()
        try:
            acknowledge(connection, message_id)
            log_event(connection, "mail.ack", {"id": message_id, "source": "api_v1"})
        finally:
            connection.close()
        return JSONResponse({"ok": True, "id": message_id})

    @app.post("/api/v1/mails/{message_id}/label")
    async def v1_mail_label(request: Request, message_id: int) -> JSONResponse:
        require_api_auth(request)
        body = await _json_body(request)
        category = _category_or_none(str(body.get("category", "")).strip())
        if category is None:
            return JSONResponse({"ok": False, "error": "无效的类别"}, status_code=400)
        raw_tags = body.get("tags", [])
        if isinstance(raw_tags, str):
            tags = tuple(t.strip() for t in raw_tags.replace("，", ",").split(",") if t.strip())
        elif isinstance(raw_tags, list):
            tags = tuple(str(t).strip() for t in raw_tags if str(t).strip())
        else:
            tags = ()

        result = Classification(
            importance=IMPORTANCE_BY_CATEGORY[category],
            category=category,
            notify=NOTIFY_BY_CATEGORY.get(category, Notify.NONE),
            tags=tags,
            reason="人工改判",
        )
        connection = deps.open_conn()
        try:
            repo = deps.mail_repo(connection)
            message = repo.get(message_id)
            if not message:
                return JSONResponse({"ok": False, "error": "邮件不存在"}, status_code=404)
            repo.set_classification(message_id, result)
            rule = deps.classifier().learn(
                sender=message.sender,
                subject=message.subject,
                category=category,
                tags=tags,
                evidence=message.message_id,
            )
            log_event(
                connection,
                "mail.relabel",
                {"id": message_id, "category": category.value, "rule": rule, "source": "api_v1"},
            )
            updated = repo.get(message_id) or message
        finally:
            connection.close()
        return JSONResponse({"ok": True, "message": _serialize_mail(updated), "rule": rule})

    @app.post("/api/v1/reminders/{mail_id}/ack")
    async def v1_reminder_ack(request: Request, mail_id: int) -> JSONResponse:
        require_api_auth(request)
        connection = deps.open_conn()
        try:
            acknowledge(connection, mail_id)
            log_event(connection, "reminder.ack", {"mail_id": mail_id, "source": "api_v1"})
        finally:
            connection.close()
        return JSONResponse({"ok": True, "mail_id": mail_id})

    @app.post("/api/v1/mail/sync")
    async def v1_mail_sync(request: Request) -> JSONResponse:
        require_api_auth(request)
        if not settings.mail_configured:
            return JSONResponse({"ok": False, "error": "未配置邮箱账号"}, status_code=400)

        def _run_sync() -> dict[str, Any]:
            connection = deps.open_conn()
            try:
                repo = deps.mail_repo(connection)
                source = ImapMailSource(settings, repo, deps.classifier())
                res = source.sync()
                return {
                    "ok": res.ok,
                    "scanned": res.scanned,
                    "new": res.new,
                    "summary": res.summary(),
                    "errors": list(res.errors),
                    "counts": repo.counts(),
                }
            finally:
                connection.close()

        payload = await asyncio.to_thread(_run_sync)
        return JSONResponse(payload, status_code=200 if payload["ok"] else 502)

    # ---- 每日复盘 ----
    @app.get("/api/v1/reviews")
    async def v1_reviews_list(request: Request) -> JSONResponse:
        require_api_auth(request)
        try:
            limit = max(1, min(90, int(request.query_params.get("limit", "30"))))
        except ValueError:
            limit = 30
        review_dir = settings.vault_dir / "reviews"
        items: list[dict[str, Any]] = []
        if review_dir.is_dir():
            paths = sorted(
                (p for p in review_dir.glob("*.md") if p.stem[:4].isdigit()),
                reverse=True,
            )[:limit]
            for path in paths:
                content = path.read_text(encoding="utf-8")
                items.append(
                    {
                        "day": path.stem,
                        "summary": deps.review_summary(content),
                        "size": len(content),
                    }
                )
        with deps.review_lock:
            status = dict(deps.review_state)
        return JSONResponse({"ok": True, "status": status, "reviews": items})

    @app.get("/api/v1/reviews/{day_iso}")
    async def v1_review_detail(request: Request, day_iso: str) -> JSONResponse:
        require_api_auth(request)
        try:
            day = date.fromisoformat(day_iso)
        except ValueError:
            return JSONResponse({"ok": False, "error": "日期格式须为 YYYY-MM-DD"}, status_code=400)
        path = settings.vault_dir / "reviews" / f"{day.isoformat()}.md"
        if not path.is_file():
            return JSONResponse(
                {
                    "ok": True,
                    "day": day.isoformat(),
                    "exists": False,
                    "markdown": "",
                    "html": "",
                    "summary": "",
                }
            )
        markdown = path.read_text(encoding="utf-8")
        return JSONResponse(
            {
                "ok": True,
                "day": day.isoformat(),
                "exists": True,
                "markdown": markdown,
                "html": str(deps.render_markdown(markdown)),
                "summary": deps.review_summary(markdown),
            }
        )

    @app.post("/api/v1/reviews/run")
    async def v1_review_run(request: Request) -> JSONResponse:
        require_api_auth(request)
        deps.start_review_worker()
        with deps.review_lock:
            status = dict(deps.review_state)
        return JSONResponse({"ok": True, **status})

    # ---- 知识检索与文档片段 ----
    @app.get("/api/v1/search")
    async def v1_search(request: Request) -> JSONResponse:
        require_api_auth(request)
        query = request.query_params.get("q", "").strip()
        if not query:
            return JSONResponse({"ok": True, "query": "", "hits": [], "mails": []})

        def _do_search() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
            connection = deps.open_conn()
            try:
                index = deps.index_of(connection)
                index.sync()
                raw_hits = index.search(query, limit=15)
                raw_mails = deps.mail_repo(connection).search_mail(query, limit=12)
            finally:
                connection.close()
            hits_out = [
                {
                    "path": hit.path,
                    "display_path": display_path(hit.path),
                    "start_line": hit.start_line,
                    "end_line": hit.end_line,
                    "score": hit.score,
                    "snippet": hit.snippet,
                    "citation": hit.citation,
                }
                for hit in raw_hits
            ]
            mails_out = [_serialize_mail(msg) for msg in raw_mails]
            return hits_out, mails_out

        hits, mails = await asyncio.to_thread(_do_search)
        return JSONResponse({"ok": True, "query": query, "hits": hits, "mails": mails})

    @app.get("/api/v1/doc")
    async def v1_doc(request: Request) -> JSONResponse:
        require_api_auth(request)
        raw_path = request.query_params.get("path", "").strip()
        if not raw_path:
            return JSONResponse({"ok": False, "error": "缺少 path 参数"}, status_code=400)
        path = Path(raw_path).expanduser().resolve()
        roots = [root.resolve() for root in settings.index_roots]
        if not any(path == root or root in path.parents for root in roots):
            return JSONResponse({"ok": False, "error": "只能查看索引目录内的文件"}, status_code=403)
        if not path.is_file():
            return JSONResponse({"ok": False, "error": "文件不存在"}, status_code=404)
        try:
            start = max(1, int(request.query_params.get("start", "1") or 1))
            end = max(start, int(request.query_params.get("end", str(start + 50)) or start + 50))
        except ValueError:
            start, end = 1, 51
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        left = max(1, start - 20)
        right = min(len(lines), end + 30)
        excerpt = [{"line": n, "text": lines[n - 1]} for n in range(left, right + 1)]
        return JSONResponse(
            {
                "ok": True,
                "path": str(path),
                "display_path": display_path(str(path)),
                "start": start,
                "end": end,
                "total_lines": len(lines),
                "excerpt": excerpt,
            }
        )

    # ---- 墨水屏状态、预览图与推屏 ----
    def _eink_preview_file() -> Path:
        st = load_eink_state(eink_state_path(settings))
        if st.last_png:
            candidate = Path(st.last_png).expanduser()
            if candidate.is_file():
                return candidate
        return settings.data_dir / "eink_latest.png"

    def _eink_status_payload() -> dict[str, Any]:
        st = load_eink_state(eink_state_path(settings))
        preview = _eink_preview_file()
        has_preview = preview.is_file()
        mtime = int(preview.stat().st_mtime) if has_preview else 0
        return {
            "ok": True,
            "enabled": settings.eink_enabled,
            "has_preview": has_preview,
            "last_pushed_at": st.last_pushed_at,
            "last_hash": st.last_hash[:10] if st.last_hash else "",
            "last_error": st.last_error,
            "mtime": mtime,
        }

    @app.get("/api/v1/eink/status")
    async def v1_eink_status(request: Request) -> JSONResponse:
        require_api_auth(request)
        return JSONResponse(_eink_status_payload())

    @app.get("/api/v1/eink/preview.png")
    async def v1_eink_preview(request: Request) -> Any:
        require_api_auth(request)
        preview = _eink_preview_file()
        if not preview.is_file():
            return JSONResponse({"ok": False, "error": "尚无墨水屏预览图"}, status_code=404)
        return FileResponse(
            preview,
            media_type="image/png",
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/v1/eink/render")
    async def v1_eink_render(request: Request) -> JSONResponse:
        require_api_auth(request)
        result = await asyncio.to_thread(sync_eink, settings, push=False, force=True)
        payload = _eink_status_payload()
        payload.update(
            {
                "ok": result.ok,
                "reason": result.reason,
                "content_hash": result.content_hash[:10] if result.content_hash else "",
            }
        )
        return JSONResponse(payload, status_code=200 if result.ok else 502)

    @app.post("/api/v1/eink/push")
    async def v1_eink_push(request: Request) -> JSONResponse:
        require_api_auth(request)
        if not settings.eink_enabled:
            return JSONResponse({"ok": False, "error": "未启用墨水屏功能"}, status_code=400)
        body = await _json_body(request)
        force = bool(body.get("force", False))
        result = await asyncio.to_thread(sync_eink, settings, push=True, force=force)
        payload = _eink_status_payload()
        payload.update(
            {
                "ok": result.ok,
                "pushed": result.pushed,
                "skipped": result.skipped,
                "reason": result.reason,
                "content_hash": result.content_hash[:10] if result.content_hash else "",
            }
        )
        return JSONResponse(payload, status_code=200 if result.ok else 502)

    # ---- 代理流量统计 ----
    def _traffic_payload(target_day: date, today_date: date) -> dict[str, Any]:
        traffic = load_traffic_report(
            settings,
            target_day,
            top_n=10,
            trend_days=7,
            refresh_remote=False,
        )
        return {
            "ok": True,
            "day": target_day.isoformat(),
            "prev_day": (target_day - timedelta(days=1)).isoformat(),
            "next_day": (target_day + timedelta(days=1)).isoformat(),
            "is_today": target_day == today_date,
            "total_bytes": traffic.total,
            "upload_bytes": traffic.upload,
            "download_bytes": traffic.download,
            "direct_bytes": traffic.direct_total,
            "total_label": fmt_bytes(traffic.total),
            "upload_label": fmt_bytes(traffic.upload),
            "download_label": fmt_bytes(traffic.download),
            "direct_label": fmt_bytes(traffic.direct_total),
            "warnings": list(traffic.warnings),
            "machines": [
                {
                    "name": m.name,
                    "label": m.label,
                    "total_bytes": m.total,
                    "total_label": fmt_bytes(m.total),
                    "upload_bytes": m.upload,
                    "download_bytes": m.download,
                    "pct": m.pct,
                    "available": m.available,
                    "stale": m.stale,
                    "synced_at": m.synced_at,
                    "error": m.error,
                }
                for m in traffic.machines
            ],
            "top_processes": [
                {
                    "name": item.name,
                    "upload": item.upload,
                    "download": item.download,
                    "total": item.total,
                    "total_label": fmt_bytes(item.total),
                    "pct": item.pct,
                }
                for item in traffic.top_processes
            ],
            "top_hosts": [
                {
                    "name": item.name,
                    "upload": item.upload,
                    "download": item.download,
                    "total": item.total,
                    "total_label": fmt_bytes(item.total),
                    "pct": item.pct,
                }
                for item in traffic.top_hosts
            ],
            "top_nodes": [
                {
                    "name": item.name,
                    "upload": item.upload,
                    "download": item.download,
                    "total": item.total,
                    "total_label": fmt_bytes(item.total),
                    "pct": item.pct,
                }
                for item in traffic.top_nodes
            ],
            "trend_7d": [
                {
                    "day": pt.day,
                    "upload": pt.upload,
                    "download": pt.download,
                    "total": pt.total,
                    "total_label": fmt_bytes(pt.total),
                }
                for pt in traffic.trend_7d
            ],
        }

    @app.get("/api/v1/traffic")
    async def v1_traffic(request: Request) -> JSONResponse:
        require_api_auth(request)
        today_iso, _ = deps.today_label()
        today_date = date.fromisoformat(today_iso)
        raw = request.query_params.get("date", "").strip() or today_iso
        try:
            target_day = date.fromisoformat(raw)
        except ValueError:
            return JSONResponse({"ok": False, "error": "日期格式须为 YYYY-MM-DD"}, status_code=400)
        payload = await asyncio.to_thread(_traffic_payload, target_day, today_date)
        return JSONResponse(payload)

    @app.post("/api/v1/traffic/refresh")
    async def v1_traffic_refresh(request: Request) -> JSONResponse:
        require_api_auth(request)
        await asyncio.to_thread(sync_all_remote_traffic, settings)
        today_iso, _ = deps.today_label()
        today_date = date.fromisoformat(today_iso)
        payload = await asyncio.to_thread(_traffic_payload, today_date, today_date)
        return JSONResponse(payload)

    # ---- 个人博客 ----
    @app.get("/api/v1/blog")
    async def v1_blog_list(request: Request) -> JSONResponse:
        require_api_auth(request)
        tz = ZoneInfo(settings.timezone)
        posts = list_posts(settings.vault_dir / "blog", limit=50)
        items = [
            {
                "slug": post.slug,
                "title": post.title,
                "excerpt": post.excerpt,
                "updated_at": datetime.fromtimestamp(post.updated, tz=tz).isoformat(),
            }
            for post in posts
        ]
        return JSONResponse({"ok": True, "posts": items})

    @app.get("/api/v1/blog/{slug}")
    async def v1_blog_detail(request: Request, slug: str) -> JSONResponse:
        require_api_auth(request)
        post = read_post(settings.vault_dir / "blog", slug)
        if not post:
            return JSONResponse({"ok": False, "error": "文章不存在"}, status_code=404)
        tz = ZoneInfo(settings.timezone)
        return JSONResponse(
            {
                "ok": True,
                "post": {
                    "slug": post.slug,
                    "title": post.title,
                    "excerpt": post.excerpt,
                    "markdown": post.body,
                    "html": str(deps.render_markdown(post.body)),
                    "updated_at": datetime.fromtimestamp(post.updated, tz=tz).isoformat(),
                },
            }
        )
