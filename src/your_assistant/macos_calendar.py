"""macOS 日历（EventKit）读写适配与待办同步。

使用零额外 Python 依赖的轻量原生 Swift EventKit helper（按需编译到 `data/bin/ya-calendar`）：
- 毫秒级读写 iCloud / 本地全部日历，不拉起日历.app 窗口，支持重复日程。
- 写入待办时走幂等 `sync_key`（存在则更新标题/时间/勾选状态，不重复创建）。
- 非 macOS 环境或未授权时返回清晰错误，测试环境通过依赖注入隔离。
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .config import Settings
from .models import CalendarEvent
from .ports import CalendarStore
from .tasks import Task, day_path, read_tasks

_SWIFT_HELPER_SOURCE = r"""
import EventKit
import Foundation

struct EventDTO: Codable {
    let id: String
    let calendar: String
    let title: String
    let start: String
    let end: String
    let all_day: Bool
    let location: String
    let notes: String
}

struct CalendarDTO: Codable {
    let id: String
    let title: String
    let source: String
    let writable: Bool
}

func fail(_ msg: String, code: Int32 = 1) -> Never {
    FileHandle.standardError.write(Data((msg + "\n").utf8))
    exit(code)
}

func requestAccess(_ store: EKEventStore) {
    let sem = DispatchSemaphore(value: 0)
    var granted = false
    var errMsg = ""
    if #available(macOS 14.0, *) {
        store.requestFullAccessToEvents { ok, err in
            granted = ok
            if let err = err { errMsg = err.localizedDescription }
            sem.signal()
        }
    } else {
        store.requestAccess(to: .event) { ok, err in
            granted = ok
            if let err = err { errMsg = err.localizedDescription }
            sem.signal()
        }
    }
    _ = sem.wait(timeout: .now() + 30)
    if !granted {
        fail(
            "未获得 macOS 日历访问权限（系统设置 → 隐私与安全性 → 日历）。\(errMsg)",
            code: 2
        )
    }
}

let isoOut: ISO8601DateFormatter = {
    let f = ISO8601DateFormatter()
    f.timeZone = TimeZone.current
    f.formatOptions = [.withInternetDateTime]
    return f
}()

func parseDate(_ s: String) -> Date {
    let f = DateFormatter()
    f.locale = Locale(identifier: "en_US_POSIX")
    f.timeZone = TimeZone.current
    f.dateFormat = "yyyy-MM-dd"
    guard let d = f.date(from: s) else { fail("无效日期格式：\(s)") }
    return d
}

func parseDateTime(_ dateStr: String, _ timeStr: String) -> Date {
    let f = DateFormatter()
    f.locale = Locale(identifier: "en_US_POSIX")
    f.timeZone = TimeZone.current
    f.dateFormat = "yyyy-MM-dd HH:mm"
    guard let d = f.date(from: "\(dateStr) \(timeStr)") else {
        fail("无效时间格式：\(dateStr) \(timeStr)")
    }
    return d
}

func toDTO(_ ev: EKEvent) -> EventDTO {
    return EventDTO(
        id: ev.eventIdentifier ?? "",
        calendar: ev.calendar?.title ?? "",
        title: ev.title ?? "",
        start: isoOut.string(from: ev.startDate),
        end: isoOut.string(from: ev.endDate),
        all_day: ev.isAllDay,
        location: ev.location ?? "",
        notes: ev.notes ?? ""
    )
}

func parseFlags(_ args: [String]) -> [String: String] {
    var out: [String: String] = [:]
    var i = 0
    while i < args.count {
        let a = args[i]
        if a.hasPrefix("--") {
            let key = String(a.dropFirst(2))
            if i + 1 < args.count && !args[i + 1].hasPrefix("--") {
                out[key] = args[i + 1]
                i += 2
            } else {
                out[key] = "true"
                i += 1
            }
        } else {
            i += 1
        }
    }
    return out
}

func findOrCreateCalendar(_ store: EKEventStore, name: String) -> EKCalendar {
    let all = store.calendars(for: .event)
    if let exact = all.first(where: { $0.title == name && $0.allowsContentModifications }) {
        return exact
    }
    if let ci = all.first(where: {
        $0.title.lowercased() == name.lowercased() && $0.allowsContentModifications
    }) {
        return ci
    }
    let cal = EKCalendar(for: .event, eventStore: store)
    cal.title = name
    if let defSrc = store.defaultCalendarForNewEvents?.source {
        cal.source = defSrc
    } else if let src = store.sources.first(where: {
        $0.sourceType == .calDAV || $0.sourceType == .local
    }) {
        cal.source = src
    } else if let first = store.sources.first {
        cal.source = first
    } else {
        fail("未找到可用的 macOS 日历账户源，无法创建日历：\(name)")
    }
    do {
        try store.saveCalendar(cal, commit: true)
        return cal
    } catch {
        if let fallback = store.defaultCalendarForNewEvents {
            return fallback
        }
        fail("创建日历失败（\(name)）：\(error.localizedDescription)")
    }
}

func writeJSON<T: Encodable>(_ value: T) {
    let enc = JSONEncoder()
    enc.outputFormatting = [.withoutEscapingSlashes]
    do {
        let data = try enc.encode(value)
        FileHandle.standardOutput.write(data)
        FileHandle.standardOutput.write(Data("\n".utf8))
    } catch {
        fail("JSON 编码失败：\(error.localizedDescription)")
    }
}

let argv = Array(CommandLine.arguments.dropFirst())
guard let cmd = argv.first else {
    fail("用法: ya-calendar <calendars|list|upsert> [options]")
}
let flags = parseFlags(Array(argv.dropFirst()))

let store = EKEventStore()
requestAccess(store)

switch cmd {
case "calendars":
    let items = store.calendars(for: .event).map { cal in
        CalendarDTO(
            id: cal.calendarIdentifier,
            title: cal.title,
            source: cal.source?.title ?? "",
            writable: cal.allowsContentModifications
        )
    }
    writeJSON(items)

case "list":
    guard let dateStr = flags["date"] else { fail("缺少 --date YYYY-MM-DD") }
    let days = max(1, Int(flags["days"] ?? "1") ?? 1)
    let start = parseDate(dateStr)
    let end = Calendar.current.date(byAdding: .day, value: days, to: start)!
    let pred = store.predicateForEvents(withStart: start, end: end, calendars: nil)
    let events = store.events(matching: pred).sorted { a, b in
        if a.isAllDay != b.isAllDay { return a.isAllDay && !b.isAllDay }
        return a.startDate < b.startDate
    }
    writeJSON(events.map(toDTO))

case "upsert":
    guard let calName = flags["calendar"], !calName.isEmpty else { fail("缺少 --calendar") }
    guard let title = flags["title"], !title.isEmpty else { fail("缺少 --title") }
    guard let dateStr = flags["date"], !dateStr.isEmpty else { fail("缺少 --date") }

    let cal = findOrCreateCalendar(store, name: calName)
    let dayStart = parseDate(dateStr)
    let dayEnd = Calendar.current.date(byAdding: .day, value: 1, to: dayStart)!
    let syncKey = flags["sync-key"] ?? ""
    let marker = syncKey.isEmpty ? "" : "[ya-sync:\(syncKey)]"

    var target: EKEvent? = nil
    if !marker.isEmpty {
        let pred = store.predicateForEvents(withStart: dayStart, end: dayEnd, calendars: [cal])
        target = store.events(matching: pred).first { ($0.notes ?? "").contains(marker) }
    }

    let ev = target ?? EKEvent(eventStore: store)
    ev.calendar = cal
    ev.title = title
    ev.location = flags["location"] ?? ""

    let rawNotes = flags["notes"] ?? ""
    if !marker.isEmpty && !rawNotes.contains(marker) {
        ev.notes = rawNotes.isEmpty ? marker : "\(rawNotes)\n\(marker)"
    } else {
        ev.notes = rawNotes
    }

    let isAllDay = (flags["all-day"] == "true") || ((flags["start"] ?? "").isEmpty)
    if isAllDay {
        ev.isAllDay = true
        ev.startDate = dayStart
        ev.endDate = dayStart
    } else {
        let s = parseDateTime(dateStr, flags["start"]!)
        let e: Date
        if let endStr = flags["end"], !endStr.isEmpty {
            let parsedEnd = parseDateTime(dateStr, endStr)
            e = parsedEnd > s ? parsedEnd : s.addingTimeInterval(1800)
        } else {
            e = s.addingTimeInterval(1800)
        }
        ev.isAllDay = false
        ev.startDate = s
        ev.endDate = e
    }

    do {
        try store.save(ev, span: .thisEvent, commit: true)
        writeJSON(toDTO(ev))
    } catch {
        fail("写入日历事件失败：\(error.localizedDescription)")
    }

default:
    fail("未知子命令：\(cmd)")
}
"""

_TIMED_TASK_RE = re.compile(
    r"^(?P<start>\d{1,2}:\d{2})(?:\s*[-~～]\s*(?P<end>\d{1,2}:\d{2}))?\s+(?P<rest>.+)$"
)
_SYNC_MARKER_PREFIX = "[ya-sync:task:"


class CalendarError(RuntimeError):
    """macOS 日历访问或写入异常。"""


@dataclass(frozen=True)
class CalendarSyncItem:
    title: str
    sync_key: str
    all_day: bool
    start_time: str = ""
    end_time: str = ""
    done: bool = False
    event_id: str = ""


@dataclass(frozen=True)
class CalendarSyncResult:
    day: str
    calendar_name: str
    synced: tuple[CalendarSyncItem, ...] = ()
    dry_run: bool = False


def parse_task_schedule(task: Task) -> tuple[str, str, str, bool]:
    """从任务标题提取可选时段前缀。

    示例：
    - `14:00 组会` (minutes=60) -> `("组会", "14:00", "15:00", False)`
    - `14:00-15:30 组会` -> `("组会", "14:00", "15:30", False)`
    - `跑 VLA benchmark` -> `("跑 VLA benchmark", "", "", True)`
    """
    m = _TIMED_TASK_RE.match(task.title.strip())
    if not m:
        return task.title.strip(), "", "", True

    start_raw = m.group("start")
    end_raw = m.group("end") or ""
    clean_title = m.group("rest").strip()
    try:
        sh, sm = (int(p) for p in start_raw.split(":", 1))
        if not (0 <= sh <= 23 and 0 <= sm <= 59):
            return task.title.strip(), "", "", True
        start_dt = datetime.combine(date(2000, 1, 1), time(sh, sm))
    except ValueError:
        return task.title.strip(), "", "", True

    start_str = f"{sh:02d}:{sm:02d}"
    if end_raw:
        try:
            eh, em = (int(p) for p in end_raw.split(":", 1))
            if 0 <= eh <= 23 and 0 <= em <= 59:
                end_str = f"{eh:02d}:{em:02d}"
                if end_str > start_str:
                    return clean_title, start_str, end_str, False
        except ValueError:
            pass

    end_dt = start_dt + timedelta(minutes=max(15, task.minutes))
    if end_dt.date() > start_dt.date():
        end_str = "23:59"
    else:
        end_str = f"{end_dt.hour:02d}:{end_dt.minute:02d}"
    return clean_title, start_str, end_str, False


def task_sync_key(day_iso: str, title: str) -> str:
    digest = hashlib.sha1(title.strip().encode("utf-8")).hexdigest()[:10]
    return f"task:{day_iso}:{digest}"


def _helper_hash() -> str:
    return hashlib.sha256(_SWIFT_HELPER_SOURCE.encode("utf-8")).hexdigest()[:12]


def ensure_helper_binary(data_dir: Path) -> Path:
    """按需将原生 Swift EventKit helper 编译到 `data/bin/ya-calendar`（源码不变不重编）。"""
    if sys.platform != "darwin":
        raise CalendarError("macOS 日历（EventKit）仅支持在 macOS 上运行")
    swiftc = shutil.which("swiftc")
    if not swiftc:
        raise CalendarError("未找到 swiftc，无法编译 macOS EventKit 助手（请安装 Xcode CLT）")

    bin_dir = data_dir / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    binary = bin_dir / "ya-calendar"
    stamp = bin_dir / "ya-calendar.sha"
    expected = _helper_hash()

    if (
        binary.is_file()
        and stamp.is_file()
        and stamp.read_text(encoding="utf-8").strip() == expected
    ):
        return binary

    src = bin_dir / "ya-calendar.swift"
    src.write_text(_SWIFT_HELPER_SOURCE, encoding="utf-8")
    proc = subprocess.run(
        [swiftc, "-O", "-framework", "EventKit", str(src), "-o", str(binary)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if proc.returncode != 0:
        raise CalendarError(f"编译 EventKit 助手失败：{(proc.stderr or proc.stdout).strip()[:300]}")
    stamp.write_text(expected + "\n", encoding="utf-8")
    return binary


def _default_run(cmd: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)


def _parse_event_dto(raw: dict[str, Any], tz: ZoneInfo) -> CalendarEvent:
    start = datetime.fromisoformat(str(raw["start"])).astimezone(tz)
    end = datetime.fromisoformat(str(raw["end"])).astimezone(tz)
    return CalendarEvent(
        id=str(raw.get("id") or ""),
        calendar=str(raw.get("calendar") or ""),
        title=str(raw.get("title") or ""),
        start=start,
        end=end,
        all_day=bool(raw.get("all_day")),
        location=str(raw.get("location") or ""),
        notes=str(raw.get("notes") or ""),
    )


class MacOSCalendarStore:
    """基于原生 EventKit 的 macOS 日历适配器。"""

    def __init__(
        self,
        settings: Settings,
        *,
        binary_path: Path | None = None,
        runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
    ) -> None:
        self._settings = settings
        self._binary_path = binary_path
        self._runner = runner or _default_run
        self._tz = ZoneInfo(settings.timezone)

    def _binary(self) -> Path:
        if self._binary_path is not None:
            return self._binary_path
        return ensure_helper_binary(self._settings.data_dir)

    def _invoke(self, args: list[str], timeout: float = 35.0) -> Any:
        cmd = [str(self._binary()), *args]
        proc = self._runner(cmd, timeout)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
            raise CalendarError(detail)
        try:
            return json.loads(proc.stdout or "[]")
        except json.JSONDecodeError as exc:
            raise CalendarError(f"解析日历返回 JSON 失败：{exc}") from exc

    def list_calendars(self) -> list[dict[str, Any]]:
        data = self._invoke(["calendars"])
        return list(data) if isinstance(data, list) else []

    def list_events(self, day: date, days: int = 1) -> list[CalendarEvent]:
        data = self._invoke(["list", "--date", day.isoformat(), "--days", str(max(1, days))])
        if not isinstance(data, list):
            return []
        return [_parse_event_dto(item, self._tz) for item in data]

    def upsert_event(
        self,
        *,
        calendar_name: str,
        title: str,
        day: date,
        start_time: str = "",
        end_time: str = "",
        all_day: bool = False,
        location: str = "",
        notes: str = "",
        sync_key: str = "",
    ) -> CalendarEvent:
        args = [
            "upsert",
            "--calendar",
            calendar_name,
            "--title",
            title,
            "--date",
            day.isoformat(),
        ]
        if all_day or not start_time:
            args.append("--all-day")
        else:
            args += ["--start", start_time]
            if end_time:
                args += ["--end", end_time]
        if location:
            args += ["--location", location]
        if notes:
            args += ["--notes", notes]
        if sync_key:
            args += ["--sync-key", sync_key]
        raw = self._invoke(args)
        if not isinstance(raw, dict):
            raise CalendarError("写入日历返回格式异常")
        return _parse_event_dto(raw, self._tz)


def sync_tasks_to_calendar(
    settings: Settings,
    day: date,
    *,
    store: CalendarStore | None = None,
    calendar_name: str = "",
    dry_run: bool = False,
) -> CalendarSyncResult:
    """将 `vault/tasks/YYYY-MM-DD.md` 里的待办幂等写入 macOS 日历。

    - 带起始时间前缀（如 `14:00 组会`）写入对应时段事件；
    - 无时间前缀写入当天全天事件；
    - 统一带上 `[ya-sync:task:...]` 标记，重复执行只更新不重复创建。
    """
    cal_name = calendar_name or settings.calendar_name
    day_iso = day.isoformat()
    task_day = read_tasks(day_path(settings.vault_dir, day_iso), day_iso)
    backend = store or MacOSCalendarStore(settings)

    synced: list[CalendarSyncItem] = []
    for task in task_day.tasks:
        clean_title, start_t, end_t, all_day = parse_task_schedule(task)
        mark = "✓" if task.done else "□"
        cal_title = f"{mark} {clean_title}"
        key = task_sync_key(day_iso, task.title)
        notes = f"来自 your-assistant 待办（预计 {task.minutes} 分钟）"

        event_id = ""
        if not dry_run:
            saved = backend.upsert_event(
                calendar_name=cal_name,
                title=cal_title,
                day=day,
                start_time=start_t,
                end_time=end_t,
                all_day=all_day,
                notes=notes,
                sync_key=key,
            )
            event_id = saved.id

        synced.append(
            CalendarSyncItem(
                title=cal_title,
                sync_key=key,
                all_day=all_day,
                start_time=start_t,
                end_time=end_t,
                done=task.done,
                event_id=event_id,
            )
        )

    return CalendarSyncResult(
        day=day_iso,
        calendar_name=cal_name,
        synced=tuple(synced),
        dry_run=dry_run,
    )


def list_day_events_for_eink(
    settings: Settings,
    day: date,
    *,
    store: CalendarStore | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """拉取指定日期的 macOS 日历日程并格式化为墨水屏 C2 所需结构。

    - 过滤掉由本助手同步进去的全天待办（避免与下方「待办」清单重复展示）；
    - 保留所有原生事件以及带具体时段的任务时间块；
    - 自动高亮最近一场即将开始或正在进行的时段事件。
    """
    tz = ZoneInfo(settings.timezone)
    current = now.astimezone(tz) if now else datetime.now(tz)
    backend = store or MacOSCalendarStore(settings)
    events = backend.list_events(day, days=1)

    filtered: list[CalendarEvent] = []
    for ev in events:
        if ev.all_day and _SYNC_MARKER_PREFIX in ev.notes:
            continue
        filtered.append(ev)

    # 选出高亮项：优先最近一场尚未结束的时段事件，否则取第一条
    highlight_idx = -1
    if current.date() == day:
        for idx, ev in enumerate(filtered):
            if not ev.all_day and ev.end >= current:
                highlight_idx = idx
                break
    if highlight_idx < 0 and filtered:
        highlight_idx = 0

    result: list[dict[str, Any]] = []
    for idx, ev in enumerate(filtered):
        time_label = "全天" if ev.all_day else ev.start.astimezone(tz).strftime("%H:%M")
        result.append(
            {
                "time": time_label,
                "title": ev.title,
                "location": ev.location,
                "highlight": idx == highlight_idx,
            }
        )
    return result
