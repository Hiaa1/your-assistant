"""7.5 寸三色墨水屏（C2 像素风）数据快照、内容哈希去重与子进程推图桥接。

设计要点：
- `your-assistant` 保持零额外依赖（不引入 Pillow / bleak / lunardate）。
- 先在进程内组装快照并计算内容哈希；无变化直接跳过，零子进程、零蓝牙、零闪屏。
- 有变化时通过单实例互斥锁调用 `screen_play/.venv/bin/python` 渲染并推送。
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import subprocess
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .config import Settings
from .db import connect, migrate
from .mail import MailRepository
from .models import Importance
from .reminders import panel as reminder_panel
from .reminders import plan as reminder_plan
from .tasks import Task, day_path, read_tasks, remaining_seconds
from .weather import fetch_weather
from .weather_icons import display_condition, weather_icon

log = logging.getLogger("your-assistant.eink")

_PUSH_LOCK = threading.Lock()
_DEFAULT_TIMEOUT = 120.0
_UNSET = object()


@dataclass(frozen=True)
class EinkState:
    last_hash: str = ""
    last_pushed_at: str = ""
    last_png: str = ""
    last_error: str = ""


@dataclass(frozen=True)
class EinkRunResult:
    ok: bool
    pushed: bool
    skipped: bool
    reason: str
    content_hash: str
    out_path: Path
    snapshot_path: Path
    stdout: str = ""
    stderr: str = ""


def _clip(text: str, limit: int = 88) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)].rstrip() + "…"


def _extract_review_summary(text: str, limit: int = 88) -> str:
    """与 web._review_summary 保持一致：优先取「**一句话**：」，次取今日高亮或首段。"""
    section = ""
    for line in text.splitlines():
        if line.startswith("**一句话**："):
            return _clip(line[len("**一句话**：") :].strip(), limit)
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        if section == "今日高亮" and line.startswith("- "):
            return _clip(line[2:].strip(), limit)
    for line in text.splitlines():
        if line.startswith("- "):
            return _clip(line[2:].strip(), limit)
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith(("#", ">", "-", "*", "（")):
            return _clip(stripped, limit)
    return ""


def _latest_review(vault_dir: Path, today: date) -> dict[str, str]:
    reviews_dir = vault_dir / "reviews"
    if not reviews_dir.is_dir():
        return {"label": "昨日总结", "date": "", "summary": ""}

    today_iso = today.isoformat()
    today_file = reviews_dir / f"{today_iso}.md"
    if today_file.is_file():
        summary = _extract_review_summary(today_file.read_text(encoding="utf-8"))
        if summary:
            return {"label": "今日总结", "date": today_iso, "summary": summary}

    candidates = sorted(
        (p for p in reviews_dir.glob("*.md") if p.stem < today_iso),
        reverse=True,
    )
    for path in candidates[:5]:
        summary = _extract_review_summary(path.read_text(encoding="utf-8"))
        if summary:
            return {"label": "昨日总结", "date": path.stem, "summary": summary}
    return {"label": "昨日总结", "date": "", "summary": ""}


def _collect_mail(settings: Settings, today: date) -> dict[str, Any]:
    if not settings.db_path.exists():
        return {"today_count": 0, "unread_count": 0, "reminder_count": 0, "items": []}

    tz = ZoneInfo(settings.timezone)
    conn = connect(settings.db_path)
    try:
        migrate(conn)
        repo = MailRepository(conn)
        recent = repo.list_recent(limit=300)
        today_mails = [
            msg for msg in recent if msg.sent_at and msg.sent_at.astimezone(tz).date() == today
        ]
        unread = repo.list_unread(limit=50)
        reminder_plan(conn)
        reminders = [
            item
            for item in reminder_panel(conn, limit=20)
            if item.importance in ("critical", "high")
        ]

        items: list[dict[str, Any]] = []
        seen_subjects: set[str] = set()
        for msg in unread:
            if msg.importance in (Importance.CRITICAL, Importance.HIGH):
                subj = msg.subject or "（无主题）"
                seen_subjects.add(subj)
                items.append({"tag": "重要", "subject": subj, "urgent": True})
                if len(items) >= 2:
                    break
        if len(items) < 2:
            for msg in unread:
                subj = msg.subject or "（无主题）"
                if subj in seen_subjects:
                    continue
                seen_subjects.add(subj)
                items.append({"tag": "未读", "subject": subj, "urgent": False})
                if len(items) >= 2:
                    break

        return {
            "today_count": len(today_mails),
            "unread_count": len(unread),
            "reminder_count": len(reminders),
            "items": items,
        }
    finally:
        conn.close()


def _format_minutes(minutes: int) -> str:
    minutes = max(0, int(minutes))
    if minutes <= 60:
        return f"{minutes}m"
    hours, rest = divmod(minutes, 60)
    return f"{hours}h{rest}m" if rest else f"{hours}h"


def _task_live_spent_seconds(task: Task, now: datetime) -> int:
    used = max(0, int(task.spent))
    if not task.started_at:
        return used
    delta = max(0, int((now - task.started_at).total_seconds()))
    if task.counting_up:
        return used + delta
    return min(task.total_seconds, used + delta)


def _task_timing(task: Task, now: datetime) -> tuple[str, int, int]:
    spent_secs = _task_live_spent_seconds(task, now)
    spent_min = max(1, spent_secs // 60) if spent_secs > 0 else 0
    rem_secs = 0 if task.done else remaining_seconds(task, now)
    rem_min = math.ceil(rem_secs / 60) if rem_secs > 0 else 0
    running = bool(task.started_at and not task.done)

    if task.done:
        badge = f"用{_format_minutes(spent_min)}" if spent_min > 0 else ""
    elif running and task.counting_up:
        badge = f"已{_format_minutes(spent_min)}"
    elif running:
        badge = f"剩{_format_minutes(rem_min)}"
    elif spent_secs >= task.total_seconds:
        badge = f"已{_format_minutes(spent_min)}"
    elif spent_secs > 0:
        badge = f"剩{_format_minutes(rem_min)}"
    else:
        badge = f"剩{_format_minutes(task.minutes)}" if task.minutes > 0 else ""

    return badge, spent_min, rem_min


def _collect_tasks(settings: Settings, today: date, *, now: datetime) -> list[dict[str, Any]]:
    data = read_tasks(day_path(settings.vault_dir, today.isoformat()), today.isoformat())
    result: list[dict[str, Any]] = []
    for task in data.tasks:
        running = bool(task.started_at and not task.done)
        badge, spent_min, rem_min = _task_timing(task, now)
        result.append(
            {
                "title": task.title,
                "done": task.done,
                "minutes": task.minutes,
                "spent_minutes": spent_min,
                "remaining_minutes": rem_min,
                "counting_up": task.counting_up,
                "running": running,
                "urgent": running,
                "badge": badge,
            }
        )
    return result


def _normalize_weather(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    if not raw or raw.get("temp") is None:
        return None
    desc = display_condition(str(raw.get("desc") or ""), raw.get("cloud"))
    return {
        "temp": int(raw["temp"]),
        "low": int(raw["low"]) if raw.get("low") is not None else None,
        "high": int(raw["high"]) if raw.get("high") is not None else None,
        "desc": desc,
        "icon": weather_icon(
            desc, raw.get("eink_icon") or raw.get("icon") or "unknown", bool(raw.get("night"))
        ),
    }


def _fetch_weather_with_cache(settings: Settings) -> dict[str, Any] | None:
    """拉取天气并落盘缓存（wttr.in 偶发超时时回退最近 6 小时内的缓存，避免顶栏天气消失）。"""
    cache_file = settings.data_dir / "weather_cache.json"
    live = _normalize_weather(fetch_weather())
    now_ts = datetime.now(ZoneInfo(settings.timezone)).timestamp()
    if live:
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(
                json.dumps({"at": now_ts, "data": live}, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        except OSError:
            pass
        return live
    if cache_file.is_file():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if now_ts - float(cached.get("at") or 0) <= 6 * 3600:
                return _normalize_weather(cached.get("data"))
        except (OSError, json.JSONDecodeError, ValueError):
            pass
    return None


def _normalize_events(events: Sequence[dict[str, Any]] | None) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for ev in events or ():
        title = str(ev.get("title") or "").strip()
        if not title:
            continue
        normalized.append(
            {
                "time": str(ev.get("time") or "全天"),
                "title": title,
                "location": str(ev.get("location") or "").strip(),
                "highlight": bool(ev.get("highlight", False)),
            }
        )
    return normalized


def _load_calendar_events(settings: Settings, today: date) -> list[dict[str, Any]]:
    if not settings.calendar_enabled:
        return []
    try:
        from .macos_calendar import list_day_events_for_eink
    except ImportError:
        return []
    try:
        return list_day_events_for_eink(settings, today)
    except Exception:  # noqa: BLE001 - 日历不可用时不能阻塞墨水屏渲染
        log.warning("读取 macOS 日历失败，降级为空日程", exc_info=True)
        return []


def build_snapshot(
    settings: Settings,
    day: date | None = None,
    *,
    now: datetime | None = None,
    calendar_events: Sequence[dict[str, Any]] | None = None,
    weather: Any = _UNSET,
    include_weather: bool = True,
) -> dict[str, Any]:
    """收集墨水屏 C2 画面所需的全部确定性数据（不含电池电压，避免抖动触发重刷）。"""
    tz = ZoneInfo(settings.timezone)
    ref_now = now.astimezone(tz) if now is not None else datetime.now(tz)
    today = day or ref_now.date()

    if weather is _UNSET:
        weather_data = _fetch_weather_with_cache(settings) if include_weather else None
    else:
        weather_data = _normalize_weather(weather)

    if calendar_events is None:
        events = _normalize_events(_load_calendar_events(settings, today))
    else:
        events = _normalize_events(calendar_events)

    return {
        "date": today.isoformat(),
        "weather": weather_data,
        "events": events,
        "tasks": _collect_tasks(settings, today, now=ref_now),
        "mail": _collect_mail(settings, today),
        "review": _latest_review(settings.vault_dir, today),
    }


def snapshot_hash(snapshot: dict[str, Any]) -> str:
    """对实际显示在墨水屏上的字段做规范化 SHA-256（忽略未上屏字段，避免无意义刷屏）。"""
    visible = {
        "date": snapshot.get("date"),
        "weather": snapshot.get("weather"),
        "events": snapshot.get("events"),
        "tasks": snapshot.get("tasks"),
    }
    canonical = json.dumps(visible, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def state_path(settings: Settings) -> Path:
    return settings.data_dir / "eink_state.json"


def load_state(path: Path) -> EinkState:
    if not path.is_file():
        return EinkState()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return EinkState()
    return EinkState(
        last_hash=str(raw.get("last_hash") or ""),
        last_pushed_at=str(raw.get("last_pushed_at") or ""),
        last_png=str(raw.get("last_png") or ""),
        last_error=str(raw.get("last_error") or ""),
    )


def save_state(path: Path, state: EinkState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "last_hash": state.last_hash,
        "last_pushed_at": state.last_pushed_at,
        "last_png": state.last_png,
        "last_error": state.last_error,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _default_runner(cmd: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def font_path(settings: Settings) -> Path:
    if settings.eink_font and settings.eink_font.is_file():
        return settings.eink_font
    return settings.root / "src" / "your_assistant" / "static" / "fonts" / "zpix.woff2"


def sync_eink(
    settings: Settings,
    *,
    push: bool = False,
    force: bool = False,
    out_path: Path | None = None,
    day: date | None = None,
    calendar_events: Sequence[dict[str, Any]] | None = None,
    weather: Any = _UNSET,
    include_weather: bool = True,
    battery_mv: int | None = None,
    address: str | None = None,
    runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
    timeout: float = _DEFAULT_TIMEOUT,
) -> EinkRunResult:
    """渲染（并按需通过 BLE 推送）C2 像素风墨水屏画面。

    - 当 `push=True` 且 `force=False` 且内容哈希与上次成功推送一致时，直接跳过，不拉起子进程。
    - 推送失败时不更新 `last_hash`，确保下个整点会自动重试。
    """
    settings.ensure_dirs()
    out = out_path or (settings.data_dir / "eink_latest.png")
    snap_path = settings.data_dir / "eink_snapshot.json"
    st_path = state_path(settings)

    with _PUSH_LOCK:
        snapshot = build_snapshot(
            settings,
            day=day,
            calendar_events=calendar_events,
            weather=weather,
            include_weather=include_weather,
        )
        digest = snapshot_hash(snapshot)
        prev = load_state(st_path)

        if push and not force and prev.last_hash == digest:
            log.info("墨水屏内容无变化（%s），跳过推送", digest[:10])
            return EinkRunResult(
                ok=True,
                pushed=False,
                skipped=True,
                reason="unchanged",
                content_hash=digest,
                out_path=out,
                snapshot_path=snap_path,
            )

        snap_path.write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        if runner is None:
            if not settings.eink_python.exists():
                err = f"未找到墨水屏 Python 环境：{settings.eink_python}"
                return EinkRunResult(
                    ok=False,
                    pushed=False,
                    skipped=False,
                    reason=err,
                    content_hash=digest,
                    out_path=out,
                    snapshot_path=snap_path,
                    stderr=err,
                )
            if not settings.eink_script.exists():
                err = f"未找到墨水屏渲染脚本：{settings.eink_script}"
                return EinkRunResult(
                    ok=False,
                    pushed=False,
                    skipped=False,
                    reason=err,
                    content_hash=digest,
                    out_path=out,
                    snapshot_path=snap_path,
                    stderr=err,
                )
            if not settings.eink_driver_dir.exists():
                err = f"未找到 screen_play 驱动目录：{settings.eink_driver_dir}"
                return EinkRunResult(
                    ok=False,
                    pushed=False,
                    skipped=False,
                    reason=err,
                    content_hash=digest,
                    out_path=out,
                    snapshot_path=snap_path,
                    stderr=err,
                )

        cmd = [
            str(settings.eink_python),
            str(settings.eink_script),
            "--snapshot",
            str(snap_path),
            "--driver-dir",
            str(settings.eink_driver_dir),
            "--out",
            str(out),
            "--font",
            str(font_path(settings)),
            "--mode",
            str(settings.eink_mode),
        ]
        if settings.eink_rotate in (90, 180, 270):
            cmd += ["--rotate", str(settings.eink_rotate)]
        target_addr = (address if address is not None else settings.eink_address).strip()
        if target_addr:
            cmd += ["--address", target_addr]
        if settings.eink_fast:
            cmd.append("--fast")
        if battery_mv is not None:
            cmd += ["--battery-mv", str(battery_mv)]
        if not push:
            cmd.append("--dry-run")

        exec_fn = runner or _default_runner
        try:
            proc = exec_fn(cmd, timeout)
        except subprocess.TimeoutExpired:
            err = f"墨水屏推送超时（>{timeout:.0f}s）"
            save_state(
                st_path,
                EinkState(
                    last_hash=prev.last_hash,
                    last_pushed_at=prev.last_pushed_at,
                    last_png=prev.last_png,
                    last_error=err,
                ),
            )
            return EinkRunResult(
                ok=False,
                pushed=False,
                skipped=False,
                reason=err,
                content_hash=digest,
                out_path=out,
                snapshot_path=snap_path,
                stderr=err,
            )

        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
            if push:
                save_state(
                    st_path,
                    EinkState(
                        last_hash=prev.last_hash,
                        last_pushed_at=prev.last_pushed_at,
                        last_png=prev.last_png,
                        last_error=err[:300],
                    ),
                )
            return EinkRunResult(
                ok=False,
                pushed=False,
                skipped=False,
                reason=err[:200],
                content_hash=digest,
                out_path=out,
                snapshot_path=snap_path,
                stdout=proc.stdout,
                stderr=proc.stderr,
            )

        if push:
            now_stamp = datetime.now(ZoneInfo(settings.timezone)).isoformat(timespec="seconds")
            save_state(
                st_path,
                EinkState(
                    last_hash=digest,
                    last_pushed_at=now_stamp,
                    last_png=str(out),
                    last_error="",
                ),
            )
            return EinkRunResult(
                ok=True,
                pushed=True,
                skipped=False,
                reason="pushed",
                content_hash=digest,
                out_path=out,
                snapshot_path=snap_path,
                stdout=proc.stdout,
                stderr=proc.stderr,
            )

        return EinkRunResult(
            ok=True,
            pushed=False,
            skipped=False,
            reason="rendered",
            content_hash=digest,
            out_path=out,
            snapshot_path=snap_path,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )
