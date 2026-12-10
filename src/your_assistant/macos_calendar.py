"""macOS 日历（EventKit）读写适配与待办同步。

使用零额外 Python 依赖的轻量原生 Swift EventKit helper（按需编译到 `data/bin/ya-calendar`）：
- 毫秒级读写 iCloud / 本地全部日历，不拉起日历.app 窗口，支持重复日程。
- 写入待办时走幂等 `sync_key`（存在则更新标题/时间/勾选状态，不重复创建）。
- 非 macOS 环境或未授权时返回清晰错误，测试环境通过依赖注入隔离。
"""

from __future__ import annotations

import calendar as pycal
import hashlib
import json
import math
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
from .ports import CalendarStore, Llm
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

struct DeleteDTO: Codable {
    let deleted: Bool
    let id: String
    let title: String
    let calendar: String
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

func findEventOccurrence(
    _ store: EKEventStore,
    id: String,
    occDateStr: String?
) -> EKEvent {
    if let dStr = occDateStr, !dStr.isEmpty {
        let dayStart = parseDate(dStr)
        let dayEnd = Calendar.current.date(byAdding: .day, value: 1, to: dayStart)!
        let pred = store.predicateForEvents(withStart: dayStart, end: dayEnd, calendars: nil)
        if let hit = store.events(matching: pred).first(where: { $0.eventIdentifier == id }) {
            return hit
        }
    }
    if let ev = store.event(withIdentifier: id) {
        return ev
    }
    fail("未找到对应的日历事件（id=\(id)）")
}

let argv = Array(CommandLine.arguments.dropFirst())
guard let cmd = argv.first else {
    fail("用法: ya-calendar <calendars|list|upsert|update|delete> [options]")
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
            e = parsedEnd >= s ? parsedEnd : s
        } else {
            e = s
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

case "update":
    guard let id = flags["id"], !id.isEmpty else { fail("缺少 --id") }
    guard let title = flags["title"], !title.isEmpty else { fail("缺少 --title") }
    guard let dateStr = flags["date"], !dateStr.isEmpty else { fail("缺少 --date") }

    let ev = findEventOccurrence(store, id: id, occDateStr: flags["occurrence-date"])
    if let cal = ev.calendar, !cal.allowsContentModifications {
        fail("该事件属于只读日历（\(cal.title)），无法修改")
    }

    let dayStart = parseDate(dateStr)
    ev.title = title
    if let loc = flags["location"] {
        ev.location = loc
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
            e = parsedEnd >= s ? parsedEnd : s
        } else {
            e = s
        }
        ev.isAllDay = false
        ev.startDate = s
        ev.endDate = e
    }

    do {
        try store.save(ev, span: .thisEvent, commit: true)
        writeJSON(toDTO(ev))
    } catch {
        fail("修改日历事件失败：\(error.localizedDescription)")
    }

case "delete":
    guard let id = flags["id"], !id.isEmpty else { fail("缺少 --id") }
    let ev = findEventOccurrence(store, id: id, occDateStr: flags["occurrence-date"])
    if let cal = ev.calendar, !cal.allowsContentModifications {
        fail("该事件属于只读日历（\(cal.title)），无法删除")
    }
    let title = ev.title ?? ""
    let calTitle = ev.calendar?.title ?? ""
    do {
        try store.remove(ev, span: .thisEvent, commit: true)
        writeJSON(DeleteDTO(deleted: true, id: id, title: title, calendar: calTitle))
    } catch {
        fail("删除日历事件失败：\(error.localizedDescription)")
    }

default:
    fail("未知子命令：\(cmd)")
}
"""

_TIMED_TASK_RE = re.compile(
    r"^(?P<start>\d{1,2}[:：]\d{2})(?:\s*[-~～]\s*(?P<end>\d{1,2}[:：]\d{2}))?\s+(?P<rest>.+)$"
)
_SYNC_MARKER_PREFIX = "[ya-sync:task:"
DEFAULT_EVENT_MINUTES = 30
HOUR_HEIGHT_PX = 44

_WEEKDAY_NAMES_ZH = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
_WEEKDAY_CHAR_MAP = {
    "一": 0,
    "1": 0,
    "二": 1,
    "2": 1,
    "三": 2,
    "3": 2,
    "四": 3,
    "4": 3,
    "五": 4,
    "5": 4,
    "六": 5,
    "6": 5,
    "日": 6,
    "天": 6,
    "7": 6,
}
_CN_DIGIT_MAP = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
_NL_CUE_RE = re.compile(
    r"(今天|今日|明天|明日|后天|大后天|今晚|明晚|今早|明早|本周|这周|下周|周[一二三四五六日天1-7]|"
    r"星期[一二三四五六日天1-7]|礼拜[一二三四五六日天1-7]|\d{1,2}月\d{1,2}[日号]?|\d{4}-\d{1,2}-\d{1,2}|"
    r"凌晨|早上|早晨|上午|清早|中午|下午|午后|傍晚|晚上|夜里|"
    r"(\d{1,2}|[一二两三四五六七八九十]{1,2})点|小时|分钟|半个?小时后|@|在[^\s，,。]{1,12})"
)
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DELETE_INTENT_RE = re.compile(r"(删除|删掉|移除|去掉|取消|撤销|不要了)")
_UPDATE_INTENT_RE = re.compile(
    r"(修改|改到|改成|改为|改名|改一下|改回|改去|改在|"
    r"改(?:地点|地方|位置|地址|时间|日期|标题|名字|名称)|"
    r"(?:地点|地方|位置|地址|时间|日期|标题|名字|名称)改|"
    r"挪到|挪去|移到|移去|推迟|延后|提前|"
    r"换到|换成|换为|换(?:个)?(?:地点|地方|位置|地址|时间|日期)|"
    r"调整|调到|调成|顺延|变更)"
)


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


@dataclass(frozen=True)
class ParsedSchedule:
    day: date
    title: str
    start_time: str = ""
    end_time: str = ""
    all_day: bool = True
    location: str = ""
    source: str = "rule"

    def to_dict(self) -> dict[str, Any]:
        wd = _WEEKDAY_NAMES_ZH[self.day.weekday()]
        time_label = (
            "全天"
            if self.all_day
            else (f"{self.start_time}–{self.end_time}" if self.end_time else self.start_time)
        )
        return {
            "date": self.day.isoformat(),
            "date_label": f"{self.day.month}月{self.day.day}日 ({wd})",
            "title": self.title,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "all_day": self.all_day,
            "time_label": time_label,
            "location": self.location,
            "source": self.source,
        }


def parse_schedule_input(
    raw: str, *, default_minutes: int | None = None
) -> tuple[str, str, str, bool]:
    """解析单行日程文本，提取可选时间前缀。

    - 显式起止时段（如 `14:00-15:30 组会`）返回 `("组会", "14:00", "15:30", False)`；
    - 仅给开始时间（如 `14:00 组会`）：若 `default_minutes` 为 None 返回纯时间点
      `("组会", "14:00", "", False)`，否则按 `default_minutes` 计算结束时间；
    - 无时间前缀（如 `取快递`）返回全天 `("取快递", "", "", True)`。
    """
    text = raw.strip()
    if not text:
        raise ValueError("日程内容不能为空")

    m = _TIMED_TASK_RE.match(text)
    if not m:
        return text, "", "", True

    start_raw = m.group("start").replace("：", ":")
    end_raw = (m.group("end") or "").replace("：", ":")
    clean_title = m.group("rest").strip()
    if not clean_title:
        return text, "", "", True

    try:
        sh, sm = (int(p) for p in start_raw.split(":", 1))
        if not (0 <= sh <= 23 and 0 <= sm <= 59):
            return text, "", "", True
        start_dt = datetime.combine(date(2000, 1, 1), time(sh, sm))
    except ValueError:
        return text, "", "", True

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

    if default_minutes is None:
        return clean_title, start_str, "", False

    end_dt = start_dt + timedelta(minutes=max(15, default_minutes))
    if end_dt.date() > start_dt.date():
        end_str = "23:59"
    else:
        end_str = f"{end_dt.hour:02d}:{end_dt.minute:02d}"
    return clean_title, start_str, end_str, False


def parse_task_schedule(task: Task) -> tuple[str, str, str, bool]:
    """从任务标题提取可选时段前缀。

    示例：
    - `14:00 组会` (minutes=60) -> `("组会", "14:00", "15:00", False)`
    - `14:00-15:30 组会` -> `("组会", "14:00", "15:30", False)`
    - `跑 VLA benchmark` -> `("跑 VLA benchmark", "", "", True)`
    """
    text = task.title.strip()
    if not text:
        return "", "", "", True
    return parse_schedule_input(text, default_minutes=max(15, task.minutes))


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

    def update_event(
        self,
        *,
        event_id: str,
        occurrence_day: date | None = None,
        title: str,
        day: date,
        start_time: str = "",
        end_time: str = "",
        all_day: bool = False,
        location: str = "",
    ) -> CalendarEvent:
        args = [
            "update",
            "--id",
            event_id,
            "--title",
            title,
            "--date",
            day.isoformat(),
            "--location",
            location,
        ]
        if occurrence_day is not None:
            args += ["--occurrence-date", occurrence_day.isoformat()]
        if all_day or not start_time:
            args.append("--all-day")
        else:
            args += ["--start", start_time]
            if end_time:
                args += ["--end", end_time]
        raw = self._invoke(args)
        if not isinstance(raw, dict):
            raise CalendarError("修改日历返回格式异常")
        return _parse_event_dto(raw, self._tz)

    def delete_event(
        self,
        *,
        event_id: str,
        occurrence_day: date | None = None,
    ) -> bool:
        args = ["delete", "--id", event_id]
        if occurrence_day is not None:
            args += ["--occurrence-date", occurrence_day.isoformat()]
        raw = self._invoke(args)
        if not isinstance(raw, dict) or not raw.get("deleted"):
            raise CalendarError("删除日历返回格式异常")
        return True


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
    - 多个全天事件合并为一栏（标题用「；」分隔）并始终高亮；
    - 非全天事件按开始时间升序排列；尚未到达开始时间的高亮为 False，
      刷新时刻已开始/已发生（含当前整点 `start <= now`）的一律高亮。
    """
    tz = ZoneInfo(settings.timezone)
    current = now.astimezone(tz) if now else datetime.now(tz)
    backend = store or MacOSCalendarStore(settings)
    events = backend.list_events(day, days=1)

    all_day_events: list[CalendarEvent] = []
    timed_events: list[CalendarEvent] = []
    for ev in events:
        if ev.all_day and _SYNC_MARKER_PREFIX in ev.notes:
            continue
        if ev.all_day:
            all_day_events.append(ev)
        else:
            timed_events.append(ev)

    all_day_events.sort(key=lambda ev: ev.title)
    timed_events.sort(key=lambda ev: (ev.start.astimezone(tz), ev.title))

    result: list[dict[str, Any]] = []
    if all_day_events:
        if len(all_day_events) == 1:
            only = all_day_events[0]
            all_day_title = only.title
            all_day_loc = only.location
        else:
            parts = [
                f"{ev.title}({ev.location})" if ev.location else ev.title for ev in all_day_events
            ]
            all_day_title = "；".join(parts)
            all_day_loc = ""
        result.append(
            {
                "time": "全天",
                "title": all_day_title,
                "location": all_day_loc,
                "highlight": True,
            }
        )

    for ev in timed_events:
        start_local = ev.start.astimezone(tz)
        end_local = ev.end.astimezone(tz)
        start_hm = start_local.strftime("%H:%M")
        time_label = (
            f"{start_hm}-{end_local.strftime('%H:%M')}" if end_local > start_local else start_hm
        )
        result.append(
            {
                "time": time_label,
                "title": ev.title,
                "location": ev.location,
                "highlight": start_local <= current,
            }
        )
    return result


def add_day_event(
    settings: Settings,
    day: date,
    raw_text: str,
    *,
    store: CalendarStore | None = None,
    calendar_name: str = "",
    default_minutes: int | None = None,
) -> CalendarEvent:
    """将单行日程文本解析并写入 macOS 日历（仅新增，不覆盖旧事件）。"""
    title, start_t, end_t, all_day = parse_schedule_input(raw_text, default_minutes=default_minutes)
    cal_name = calendar_name or settings.calendar_name
    backend = store or MacOSCalendarStore(settings)
    return backend.upsert_event(
        calendar_name=cal_name,
        title=title,
        day=day,
        start_time=start_t,
        end_time=end_t,
        all_day=all_day,
        notes="来自 your-assistant Web 日程",
    )


def list_day_events_for_web(
    settings: Settings,
    day: date,
    *,
    store: CalendarStore | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """拉取指定日期的 macOS 日历日程并整理为 Web 首页卡片视图。

    - 过滤掉由本助手同步进去的全天待办（避免与首页「今日任务」重复）；
    - 按「全天在前，具体时段按开始时间升序」排列；
    - 对正在进行或下一场即将开始的时段事件标出状态提醒与高亮。
    """
    tz = ZoneInfo(settings.timezone)
    current = now.astimezone(tz) if now else datetime.now(tz)
    backend = store or MacOSCalendarStore(settings)
    events = backend.list_events(day, days=1)

    filtered = [ev for ev in events if not (ev.all_day and _SYNC_MARKER_PREFIX in ev.notes)]
    filtered.sort(key=lambda ev: (0 if ev.all_day else 1, ev.start.astimezone(tz), ev.title))

    is_today = current.date() == day
    has_live = False
    if is_today:
        has_live = any(
            (not ev.all_day) and ev.start.astimezone(tz) <= current < ev.end.astimezone(tz)
            for ev in filtered
        )

    next_marked = False
    items: list[dict[str, Any]] = []
    for ev in filtered:
        start_local = ev.start.astimezone(tz)
        end_local = ev.end.astimezone(tz)

        if ev.all_day:
            time_label = "全天"
            status = "all_day"
            status_label = ""
            highlight = False
        else:
            start_hm = start_local.strftime("%H:%M")
            end_hm = end_local.strftime("%H:%M")
            time_label = f"{start_hm}–{end_hm}" if end_local > start_local else start_hm
            if is_today and start_local <= current < end_local:
                status = "live"
                status_label = "进行中"
                highlight = True
            elif is_today and end_local <= current:
                status = "past"
                status_label = "已过"
                highlight = False
            elif is_today and not has_live and not next_marked and start_local > current:
                next_marked = True
                status = "next"
                mins = max(1, int((start_local - current).total_seconds() // 60))
                status_label = f"{mins} 分钟后" if mins <= 90 else "下一场"
                highlight = True
            else:
                status = "upcoming"
                status_label = ""
                highlight = False

        items.append(
            {
                "id": ev.id,
                "title": ev.title,
                "calendar": ev.calendar,
                "location": ev.location,
                "all_day": ev.all_day,
                "time_label": time_label,
                "status": status,
                "status_label": status_label,
                "highlight": highlight,
            }
        )
    return items


def _cn_to_int(raw: str) -> int | None:
    s = raw.strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if s == "十":
        return 10
    if "十" in s:
        left, right = s.split("十", 1)
        tens = _CN_DIGIT_MAP.get(left, 1) if left else 1
        ones = _CN_DIGIT_MAP.get(right, 0) if right else 0
        return tens * 10 + ones
    if len(s) == 1 and s in _CN_DIGIT_MAP:
        return _CN_DIGIT_MAP[s]
    return None


def _apply_period(hour: int, period: str) -> int:
    if period in ("下午", "午后", "傍晚", "晚上", "今晚", "明晚", "夜里"):
        if 1 <= hour <= 11:
            return hour + 12
    elif period == "中午":
        if 1 <= hour <= 6:
            return hour + 12
    elif period == "凌晨" and hour == 12:
        return 0
    return hour


def _parse_clock_token(token: str, default_period: str = "") -> tuple[int, int, str] | None:
    m_period = re.match(
        r"^(凌晨|早上|早晨|上午|清早|中午|下午|午后|傍晚|晚上|今晚|明晚|今早|明早|夜里)?\s*(.+)$",
        token.strip(),
    )
    if not m_period:
        return None
    period = m_period.group(1) or default_period
    body = m_period.group(2).strip()

    m_colon = re.match(r"^(\d{1,2})[:：](\d{2})$", body)
    if m_colon:
        h, mi = int(m_colon.group(1)), int(m_colon.group(2))
        h = _apply_period(h, period)
        if 0 <= h <= 23 and 0 <= mi <= 59:
            return h, mi, period
        return None

    m_dian = re.match(
        r"^(\d{1,2}|[一二两三四五六七八九十]{1,2})点(?:(半|一刻|三刻)|(\d{1,2}|[一二三四五六七八九十]{1,2})分?)?$",
        body,
    )
    if not m_dian:
        return None
    h = _cn_to_int(m_dian.group(1))
    if h is None:
        return None
    if m_dian.group(2) == "半":
        mi = 30
    elif m_dian.group(2) == "一刻":
        mi = 15
    elif m_dian.group(2) == "三刻":
        mi = 45
    elif m_dian.group(3):
        parsed_min = _cn_to_int(m_dian.group(3))
        if parsed_min is None:
            return None
        mi = parsed_min
    else:
        mi = 0
    h = _apply_period(h, period)
    if 0 <= h <= 23 and 0 <= mi <= 59:
        return h, mi, period
    return None


def _extract_duration_minutes(text: str) -> tuple[int | None, str]:
    patterns: list[tuple[re.Pattern[str], Callable[[re.Match[str]], int | None]]] = [
        (
            re.compile(r"(?:大概|大约|约)?(\d+|[一二两三四五六七八九十])(?:个)?半小时"),
            lambda m: (
                ((_cn_to_int(m.group(1)) or 0) * 60 + 30)
                if _cn_to_int(m.group(1)) is not None
                else None
            ),
        ),
        (
            re.compile(r"(?:大概|大约|约)?半(?:个)?小时"),
            lambda _m: 30,
        ),
        (
            re.compile(r"(?:大概|大约|约)?(\d+(?:\.\d+)?)(?:个)?小时"),
            lambda m: max(15, int(round(float(m.group(1)) * 60))),
        ),
        (
            re.compile(r"(?:大概|大约|约)?([一二两三四五六七八九十]{1,2})(?:个)?小时"),
            lambda m: (
                ((_cn_to_int(m.group(1)) or 0) * 60) if _cn_to_int(m.group(1)) is not None else None
            ),
        ),
        (
            re.compile(r"(?:大概|大约|约)?(\d+)分钟"),
            lambda m: max(5, int(m.group(1))),
        ),
    ]
    for pat, calc in patterns:
        m = pat.search(text)
        if m:
            mins = calc(m)
            if mins and mins > 0:
                cleaned = (text[: m.start()] + " " + text[m.end() :]).strip()
                return mins, cleaned
    return None, text


def _strip_span(text: str, start: int, end: int) -> str:
    return (text[:start] + " " + text[end:]).strip()


def _parse_chinese_schedule(
    raw: str,
    *,
    reference_now: datetime,
    default_minutes: int | None = None,
) -> ParsedSchedule:
    """确定性中文自然语言日程解析（离线可用，零模型延迟）。"""
    text = raw.strip()
    if not text:
        raise ValueError("日程内容不能为空")

    base_day = reference_now.date()
    target_day = base_day
    work = text
    location = ""

    # 0) 显式 @地点（放到最后或中间均可）
    m_at = re.search(r"@\s*([^\s，,。；;]{1,24})", work)
    if m_at:
        location = m_at.group(1).strip()
        work = _strip_span(work, m_at.start(), m_at.end())

    # 1) 相对偏移：「半小时后」「2小时后」「30分钟后」
    m_rel_half = re.search(r"半(?:个)?小时后", work)
    m_rel_hr = re.search(r"(\d+|[一二两三四五六七八九十]{1,2})(?:个)?小时后", work)
    m_rel_min = re.search(r"(\d+)分钟后", work)
    if m_rel_half or m_rel_hr or m_rel_min:
        if m_rel_half:
            delta = timedelta(minutes=30)
            work = _strip_span(work, m_rel_half.start(), m_rel_half.end())
        elif m_rel_hr:
            hrs = _cn_to_int(m_rel_hr.group(1)) or 1
            delta = timedelta(hours=hrs)
            work = _strip_span(work, m_rel_hr.start(), m_rel_hr.end())
        else:
            assert m_rel_min is not None
            delta = timedelta(minutes=int(m_rel_min.group(1)))
            work = _strip_span(work, m_rel_min.start(), m_rel_min.end())

        dur, work = _extract_duration_minutes(work)
        start_dt = reference_now + delta
        effective_dur = dur if dur is not None else default_minutes
        if effective_dur:
            end_dt = start_dt + timedelta(minutes=effective_dur)
            end_str = "23:59" if end_dt.date() > start_dt.date() else end_dt.strftime("%H:%M")
        else:
            end_str = ""
        title = re.sub(r"\s+", " ", work).strip(" ，,。；;的") or text
        return ParsedSchedule(
            day=start_dt.date(),
            title=title,
            start_time=start_dt.strftime("%H:%M"),
            end_time=end_str,
            all_day=False,
            location=location,
            source="rule",
        )

    # 2) 日期提取（ISO、月日、相对天、周几）
    m_iso = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", work)
    m_md = re.search(r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})[日号]?", work)
    m_wd = re.search(r"(这|本|下)?(?:周|星期|礼拜)([一二三四五六日天1-7])", work)
    m_rel_day = re.search(r"(大后天|后天|明天|明日|今天|今日)", work)
    m_compound = re.search(r"(今晚|明晚|今早|明早)", work)

    if m_iso:
        try:
            target_day = date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
            work = _strip_span(work, m_iso.start(), m_iso.end())
        except ValueError:
            pass
    elif m_md:
        yr = int(m_md.group(1)) if m_md.group(1) else base_day.year
        mo, dy = int(m_md.group(2)), int(m_md.group(3))
        try:
            cand = date(yr, mo, dy)
            if not m_md.group(1) and (base_day - cand).days > 30:
                cand = date(yr + 1, mo, dy)
            target_day = cand
            work = _strip_span(work, m_md.start(), m_md.end())
        except ValueError:
            pass
    elif m_wd:
        prefix = m_wd.group(1) or ""
        wd_idx = _WEEKDAY_CHAR_MAP[m_wd.group(2)]
        week_start = base_day - timedelta(days=base_day.weekday())
        if prefix == "下":
            target_day = week_start + timedelta(days=7 + wd_idx)
        elif prefix in ("这", "本"):
            target_day = week_start + timedelta(days=wd_idx)
        else:
            diff = (wd_idx - base_day.weekday()) % 7
            target_day = base_day + timedelta(days=diff)
        work = _strip_span(work, m_wd.start(), m_wd.end())
    elif m_rel_day:
        offset = {"今天": 0, "今日": 0, "明天": 1, "明日": 1, "后天": 2, "大后天": 3}[
            m_rel_day.group(1)
        ]
        target_day = base_day + timedelta(days=offset)
        work = _strip_span(work, m_rel_day.start(), m_rel_day.end())
    elif m_compound:
        word = m_compound.group(1)
        if word.startswith("明"):
            target_day = base_day + timedelta(days=1)

    # 3) 时长提取（在时间提取前或后均可，但先抽掉避免误撞）
    dur_minutes, work_after_dur = _extract_duration_minutes(work)

    # 4) 时间段或单时间点提取
    time_unit = (
        r"(?:(?:凌晨|早上|早晨|上午|清早|中午|下午|午后|傍晚|晚上|今晚|明晚|今早|明早|夜里)\s*)?"
        r"(?:\d{1,2}[:：]\d{2}|(?:\d{1,2}|[一二两三四五六七八九十]{1,2})点"
        r"(?:半|一刻|三刻|(?:\d{1,2}|[一二三四五六七八九十]{1,2})分?)?)"
    )
    range_re = re.compile(rf"({time_unit})\s*(?:到|至|-|~|～)\s*({time_unit})")
    single_re = re.compile(rf"({time_unit})")

    start_str = ""
    end_str = ""
    all_day = True

    m_range = range_re.search(work_after_dur)
    if m_range:
        t1 = _parse_clock_token(m_range.group(1))
        t2 = _parse_clock_token(m_range.group(2), default_period=(t1[2] if t1 else ""))
        if t1 and t2:
            sh, sm, _ = t1
            eh, em, _ = t2
            if (eh, em) <= (sh, sm) and eh < 12:
                eh += 12
            if 0 <= eh <= 23 and (eh, em) > (sh, sm):
                start_str = f"{sh:02d}:{sm:02d}"
                end_str = f"{eh:02d}:{em:02d}"
                all_day = False
                work = _strip_span(work_after_dur, m_range.start(), m_range.end())

    if all_day:
        m_single = single_re.search(work_after_dur)
        if m_single:
            t1 = _parse_clock_token(m_single.group(1))
            if t1:
                sh, sm, _ = t1
                start_str = f"{sh:02d}:{sm:02d}"
                effective_dur = dur_minutes if dur_minutes is not None else default_minutes
                if effective_dur:
                    start_dt = datetime.combine(date(2000, 1, 1), time(sh, sm))
                    end_dt = start_dt + timedelta(minutes=effective_dur)
                    end_str = (
                        "23:59"
                        if end_dt.date() > start_dt.date()
                        else f"{end_dt.hour:02d}:{end_dt.minute:02d}"
                    )
                else:
                    end_str = ""
                all_day = False
                work = _strip_span(work_after_dur, m_single.start(), m_single.end())

    if all_day and m_compound:
        work = re.sub(r"^(今晚|明晚|今早|明早)\s*", "", work).strip()

    # 清理标题里的残留连接词
    title = re.sub(r"\s+", " ", work).strip(" ，,。；;：:的")
    if not title:
        title = text

    return ParsedSchedule(
        day=target_day,
        title=title,
        start_time=start_str,
        end_time=end_str,
        all_day=all_day,
        location=location,
        source="rule",
    )


def _parse_with_llm(
    raw: str,
    *,
    reference_now: datetime,
    default_minutes: int | None,
    llm: Llm,
) -> ParsedSchedule | None:
    wd = _WEEKDAY_NAMES_ZH[reference_now.weekday()]
    end_rule = (
        f"若未提结束时间/时长则默认持续 {default_minutes} 分钟"
        if default_minutes
        else '若用户未说明结束时间或持续时长，必须填 ""（纯时间点），不要自行编造结束时间'
    )
    prompt = (
        f"当前本地时间：{reference_now.strftime('%Y-%m-%d %H:%M')}（{wd}）。\n"
        f"请把下面用户的自然语言日程解析成严格 JSON（不要输出其他文字）：\n"
        f"用户输入：{raw}\n\n"
        f"JSON 字段要求：\n"
        f'- "date": "YYYY-MM-DD"（未提及日期时填 {reference_now.date().isoformat()}）\n'
        f'- "title": string（去掉日期、时间、地点后的简洁事件标题，不能为空）\n'
        f'- "all_day": boolean（未提到具体几点时为 true）\n'
        f'- "start_time": "HH:MM"（24小时制；all_day 为 true 时填 ""）\n'
        f'- "end_time": "HH:MM"（24小时制；{end_rule}；all_day 填 ""）\n'
        f'- "location": string（提取到的地点，没有则填 ""）\n'
    )
    data = llm.complete_json("calendar_parse", prompt)
    if not isinstance(data, dict):
        return None

    date_raw = str(data.get("date") or "").strip()
    title = str(data.get("title") or "").strip()
    if not title:
        return None
    if not _ISO_DATE_RE.match(date_raw):
        target_day = reference_now.date()
    else:
        try:
            target_day = date.fromisoformat(date_raw)
        except ValueError:
            return None

    all_day = bool(data.get("all_day"))
    start_time = str(data.get("start_time") or "").strip()
    end_time = str(data.get("end_time") or "").strip()
    location = str(data.get("location") or "").strip()

    if not all_day:
        if not _HHMM_RE.match(start_time):
            all_day = True
            start_time = ""
            end_time = ""
        elif not _HHMM_RE.match(end_time) or end_time <= start_time:
            if default_minutes:
                sh, sm = (int(p) for p in start_time.split(":"))
                start_dt = datetime.combine(date(2000, 1, 1), time(sh, sm))
                end_dt = start_dt + timedelta(minutes=max(15, default_minutes))
                end_time = (
                    "23:59"
                    if end_dt.date() > start_dt.date()
                    else f"{end_dt.hour:02d}:{end_dt.minute:02d}"
                )
            else:
                end_time = ""
    else:
        start_time = ""
        end_time = ""

    return ParsedSchedule(
        day=target_day,
        title=title,
        start_time=start_time,
        end_time=end_time,
        all_day=all_day,
        location=location,
        source="llm",
    )


def parse_natural_schedule(
    raw: str,
    *,
    reference_now: datetime,
    default_minutes: int | None = None,
    llm: Llm | None = None,
) -> ParsedSchedule:
    """自然语言日程解析：快速规则直通 + 复杂表达走 LLM（失败自动降级本地中文规则）。"""
    text = raw.strip()
    if not text:
        raise ValueError("日程内容不能为空")

    # 1) 经典显式时段前缀（如 `14:00 组会` / `14:00-15:30 评审`）直接零延迟走规则
    if _TIMED_TASK_RE.match(text):
        title, start_t, end_t, all_day = parse_schedule_input(text, default_minutes=default_minutes)
        if not all_day:
            return ParsedSchedule(
                day=reference_now.date(),
                title=title,
                start_time=start_t,
                end_time=end_t,
                all_day=False,
                source="rule",
            )

    # 2) 不含任何日期/时间/地点自然语言线索的纯标题，直接按今天全天事件处理
    if not _NL_CUE_RE.search(text):
        return ParsedSchedule(
            day=reference_now.date(),
            title=text,
            all_day=True,
            source="rule",
        )

    # 3) 含自然语言线索时，若配置了 LLM 则优先走模型精准抽取（支持口语、地点、跨天）
    if llm is not None and llm.available:
        parsed = _parse_with_llm(
            text,
            reference_now=reference_now,
            default_minutes=default_minutes,
            llm=llm,
        )
        if parsed is not None:
            return parsed

    # 4) 降级到本地确定性中文规则解析器
    return _parse_chinese_schedule(
        text,
        reference_now=reference_now,
        default_minutes=default_minutes,
    )


def add_parsed_event(
    settings: Settings,
    parsed: ParsedSchedule,
    *,
    store: CalendarStore | None = None,
    calendar_name: str = "",
) -> CalendarEvent:
    """将已确认的 ParsedSchedule 写入 macOS 日历（仅新增）。"""
    cal_name = calendar_name or settings.calendar_name
    backend = store or MacOSCalendarStore(settings)
    return backend.upsert_event(
        calendar_name=cal_name,
        title=parsed.title,
        day=parsed.day,
        start_time=parsed.start_time,
        end_time=parsed.end_time,
        all_day=parsed.all_day,
        location=parsed.location,
        notes="来自 your-assistant Web 日程",
    )


def _calendar_color_key(name: str) -> str:
    known = {
        "个人": "green",
        "工作": "purple",
        "Assistant": "blue",
        "中国大陆节假日": "amber",
        "Birthdays": "rose",
    }
    if name in known:
        return known[name]
    palette = ("blue", "green", "purple", "amber", "rose")
    idx = sum(ord(ch) for ch in name) % len(palette) if name else 0
    return palette[idx]


def _event_covers_day(ev: CalendarEvent, day: date, tz: ZoneInfo) -> bool:
    start_local = ev.start.astimezone(tz)
    end_local = ev.end.astimezone(tz)
    if ev.all_day:
        start_d = start_local.date()
        end_d = end_local.date()
        if end_local > start_local and end_local.time() == time(0, 0):
            end_d = (end_local - timedelta(seconds=1)).date()
        return start_d <= day <= max(start_d, end_d)
    day_start = datetime(day.year, day.month, day.day, 0, 0, tzinfo=tz)
    day_end = day_start + timedelta(days=1)
    if end_local <= start_local:
        return start_local.date() == day
    return start_local < day_end and end_local > day_start


def _layout_timed_blocks(
    items: list[dict[str, Any]],
    *,
    start_hour: int,
    hour_height: int,
) -> list[dict[str, Any]]:
    """计算时间轴事件块位置与重叠并排列（类似 macOS 日历日视图）。"""
    if not items:
        return items

    # 按重叠簇分组，簇内用贪心列分配
    clusters: list[list[dict[str, Any]]] = []
    current_cluster: list[dict[str, Any]] = []
    cluster_end = -1.0
    for item in items:
        s_min = item["_start_min"]
        e_min = item["_end_min"]
        if not current_cluster or s_min < cluster_end:
            current_cluster.append(item)
            cluster_end = max(cluster_end, e_min)
        else:
            clusters.append(current_cluster)
            current_cluster = [item]
            cluster_end = e_min
    if current_cluster:
        clusters.append(current_cluster)

    for cluster in clusters:
        col_ends: list[float] = []
        for item in cluster:
            placed = -1
            for idx, end_val in enumerate(col_ends):
                if item["_start_min"] >= end_val:
                    placed = idx
                    col_ends[idx] = item["_end_min"]
                    break
            if placed < 0:
                placed = len(col_ends)
                col_ends.append(item["_end_min"])
            item["col"] = placed
        total_cols = max(1, len(col_ends))
        for item in cluster:
            item["cols"] = total_cols
            top_px = round((item["_start_min"] - start_hour * 60) * hour_height / 60)
            dur_px = round((item["_end_min"] - item["_start_min"]) * hour_height / 60)
            item["top_px"] = max(0, top_px)
            item["height_px"] = max(24, dur_px)
            item["left_pct"] = round(item["col"] * 100.0 / total_cols, 2)
            item["width_pct"] = round(100.0 / total_cols, 2)
            item.pop("_start_min", None)
            item.pop("_end_min", None)

    return items


def build_calendar_view(
    settings: Settings,
    selected_day: date,
    *,
    store: CalendarStore | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """构建 Mac 风格日历视图数据（左侧迷你月历 + 右侧选中日期的全天区与小时时间轴）。"""
    tz = ZoneInfo(settings.timezone)
    current = now.astimezone(tz) if now else datetime.now(tz)
    today = current.date()
    backend = store or MacOSCalendarStore(settings)

    first_of_month = selected_day.replace(day=1)
    month_grid = pycal.Calendar(firstweekday=0).monthdatescalendar(
        first_of_month.year, first_of_month.month
    )
    grid_start = month_grid[0][0]
    grid_end = month_grid[-1][-1]
    grid_days = (grid_end - grid_start).days + 1

    raw_events = backend.list_events(grid_start, days=grid_days)
    filtered = [ev for ev in raw_events if not (ev.all_day and _SYNC_MARKER_PREFIX in ev.notes)]

    # 标记当月网格中有日程的日期
    event_days: set[str] = set()
    for week in month_grid:
        for d in week:
            if any(_event_covers_day(ev, d, tz) for ev in filtered):
                event_days.add(d.isoformat())

    month_weeks = [
        [
            {
                "day": d.day,
                "iso": d.isoformat(),
                "in_month": d.month == first_of_month.month,
                "is_today": d == today,
                "is_selected": d == selected_day,
                "has_events": d.isoformat() in event_days,
            }
            for d in week
        ]
        for week in month_grid
    ]

    # 选中日期的全天事件 & 时段事件
    day_events = [ev for ev in filtered if _event_covers_day(ev, selected_day, tz)]
    day_events.sort(key=lambda ev: (0 if ev.all_day else 1, ev.start.astimezone(tz), ev.title))

    is_today = selected_day == today
    day_start_dt = datetime.combine(selected_day, time(0, 0), tzinfo=tz)
    day_end_dt = day_start_dt + timedelta(days=1)

    has_live = is_today and any(
        (not ev.all_day) and ev.start.astimezone(tz) <= current < ev.end.astimezone(tz)
        for ev in day_events
    )

    all_day_events: list[dict[str, Any]] = []
    timed_events: list[dict[str, Any]] = []
    next_marked = False

    earliest_hour = 8
    latest_hour = 22
    if is_today:
        earliest_hour = min(earliest_hour, current.hour)
        latest_hour = max(latest_hour, min(24, current.hour + 1))

    for ev in day_events:
        color = _calendar_color_key(ev.calendar)
        if ev.all_day:
            all_day_events.append(
                {
                    "id": ev.id,
                    "title": ev.title,
                    "calendar": ev.calendar,
                    "location": ev.location,
                    "color": color,
                }
            )
            continue

        start_local = ev.start.astimezone(tz)
        end_local = ev.end.astimezone(tz)
        vis_start = max(start_local, day_start_dt)
        vis_end = (
            min(end_local, day_end_dt)
            if end_local > start_local
            else vis_start + timedelta(minutes=30)
        )
        if vis_end <= vis_start:
            vis_end = min(day_end_dt, vis_start + timedelta(minutes=30))

        start_min = (vis_start - day_start_dt).total_seconds() / 60.0
        end_min = (vis_end - day_start_dt).total_seconds() / 60.0
        earliest_hour = min(earliest_hour, int(start_min // 60))
        latest_hour = max(latest_hour, min(24, int(math.ceil(end_min / 60.0))))

        start_hm = start_local.strftime("%H:%M")
        end_hm = end_local.strftime("%H:%M")
        time_label = f"{start_hm}–{end_hm}" if end_local > start_local else start_hm

        if is_today and start_local <= current < end_local:
            status = "live"
            status_label = "进行中"
            highlight = True
        elif is_today and end_local <= current:
            status = "past"
            status_label = "已过"
            highlight = False
        elif is_today and not has_live and not next_marked and start_local > current:
            next_marked = True
            status = "next"
            mins = max(1, int((start_local - current).total_seconds() // 60))
            status_label = f"{mins} 分钟后" if mins <= 90 else "下一场"
            highlight = True
        else:
            status = "upcoming"
            status_label = ""
            highlight = False

        timed_events.append(
            {
                "id": ev.id,
                "title": ev.title,
                "calendar": ev.calendar,
                "location": ev.location,
                "color": color,
                "time_label": time_label,
                "status": status,
                "status_label": status_label,
                "highlight": highlight,
                "_start_min": start_min,
                "_end_min": max(start_min + 20.0, end_min),
            }
        )

    start_hour = max(0, earliest_hour)
    end_hour = min(24, max(start_hour + 1, latest_hour))
    _layout_timed_blocks(timed_events, start_hour=start_hour, hour_height=HOUR_HEIGHT_PX)

    hours = [
        {"hour": h, "label": f"{h:02d}:00", "top_px": (h - start_hour) * HOUR_HEIGHT_PX}
        for h in range(start_hour, end_hour)
    ]
    timeline_height = (end_hour - start_hour) * HOUR_HEIGHT_PX

    now_line: dict[str, Any] | None = None
    initial_scroll_px = 0
    if is_today:
        now_min = current.hour * 60 + current.minute
        now_px = round((now_min - start_hour * 60) * HOUR_HEIGHT_PX / 60)
        if 0 <= now_px <= timeline_height:
            now_line = {"top_px": now_px, "label": current.strftime("%H:%M")}
            initial_scroll_px = max(0, now_px - HOUR_HEIGHT_PX * 2)
    elif timed_events:
        initial_scroll_px = max(0, timed_events[0]["top_px"] - HOUR_HEIGHT_PX)

    prev_month = (first_of_month - timedelta(days=1)).replace(day=1).isoformat()
    next_month = (first_of_month + timedelta(days=32)).replace(day=1).isoformat()
    wd_zh = _WEEKDAY_NAMES_ZH[selected_day.weekday()]
    wd_short = ("一", "二", "三", "四", "五", "六", "日")
    week_days: list[dict[str, Any]] = []
    for week in month_weeks:
        if any(cell["is_selected"] for cell in week):
            week_days = [{**cell, "wd": wd_short[idx]} for idx, cell in enumerate(week)]
            break

    return {
        "enabled": True,
        "error": "",
        "calendar_name": settings.calendar_name,
        "today_iso": today.isoformat(),
        "selected_iso": selected_day.isoformat(),
        "selected_label": f"{selected_day.month}月{selected_day.day}日 {wd_zh}",
        "is_today": is_today,
        "prev_day": (selected_day - timedelta(days=1)).isoformat(),
        "next_day": (selected_day + timedelta(days=1)).isoformat(),
        "prev_week": (selected_day - timedelta(days=7)).isoformat(),
        "next_week": (selected_day + timedelta(days=7)).isoformat(),
        "month_label": f"{first_of_month.year}年{first_of_month.month}月",
        "month_short": f"{first_of_month.month}月",
        "prev_month": prev_month,
        "next_month": next_month,
        "week_days": week_days,
        "month_weeks": month_weeks,
        "all_day_events": all_day_events,
        "timed_events": timed_events,
        "total_count": len(all_day_events) + len(timed_events),
        "hours": hours,
        "hour_height": HOUR_HEIGHT_PX,
        "timeline_height": timeline_height,
        "now_line": now_line,
        "initial_scroll_px": initial_scroll_px,
    }


_DATE_MENTION_RE = re.compile(
    r"(今天|今日|明天|明日|后天|大后天|今晚|明晚|今早|明早|本周|这周|下周|"
    r"(?:周|星期|礼拜)[一二三四五六日天1-7]|\d{1,2}月\d{1,2}[日号]?|\d{4}-\d{1,2}-\d{1,2})"
)
_UPDATE_SPLIT_RE = re.compile(
    r"(?:(?:地点|地方|位置|地址)(?:改(?:到|成|为|去|在)?|换(?:到|成|为)?)|"
    r"(?:改|换)(?:地点|地方|位置|地址)(?:到|成|为|去|在)?|"
    r"(?:时间|日期)改(?:到|成|为)?|"
    r"改名(?:为|成)?|推迟到|延后到|提前到|顺延到|挪到|移到|换到|换成|换为|改到|改为|改成|调整为|调整到|调到|调成)"
)
_FILLER_WORDS_RE = re.compile(
    r"(帮我|请|麻烦|把|将|删除|删掉|移除|去掉|取消|撤销|不要了|修改|改一下|一下|那个|这个|日程|事件|提醒|的)"
)


@dataclass(frozen=True)
class ParsedCalendarAction:
    action: str  # "add" | "update" | "delete"
    day: date
    title: str
    start_time: str = ""
    end_time: str = ""
    all_day: bool = True
    location: str = ""
    event_id: str = ""
    target_day: date | None = None
    target_title: str = ""
    target_time_label: str = ""
    target_calendar: str = ""
    source: str = "rule"

    def to_dict(self) -> dict[str, Any]:
        wd = _WEEKDAY_NAMES_ZH[self.day.weekday()]
        time_label = (
            "全天"
            if self.all_day
            else (f"{self.start_time}–{self.end_time}" if self.end_time else self.start_time)
        )
        t_day = self.target_day or self.day
        t_wd = _WEEKDAY_NAMES_ZH[t_day.weekday()]
        return {
            "action": self.action,
            "date": self.day.isoformat(),
            "date_label": f"{self.day.month}月{self.day.day}日 ({wd})",
            "title": self.title,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "all_day": self.all_day,
            "time_label": time_label,
            "location": self.location,
            "event_id": self.event_id,
            "target_date": t_day.isoformat() if self.event_id else "",
            "target_date_label": f"{t_day.month}月{t_day.day}日 ({t_wd})" if self.event_id else "",
            "target_title": self.target_title,
            "target_time_label": self.target_time_label,
            "target_calendar": self.target_calendar,
            "source": self.source,
        }


def _event_time_label(ev: CalendarEvent, tz: ZoneInfo) -> str:
    if ev.all_day:
        return "全天"
    s = ev.start.astimezone(tz)
    e = ev.end.astimezone(tz)
    s_hm = s.strftime("%H:%M")
    return f"{s_hm}–{e.strftime('%H:%M')}" if e > s else s_hm


def list_candidate_events(
    settings: Settings,
    reference_now: datetime,
    *,
    store: CalendarStore | None = None,
    days_back: int = 7,
    days_ahead: int = 30,
) -> list[CalendarEvent]:
    """拉取当前日期前后窗口的日程作为自然语言改/删匹配候选。"""
    backend = store or MacOSCalendarStore(settings)
    start_day = reference_now.date() - timedelta(days=days_back)
    raw = backend.list_events(start_day, days=days_back + days_ahead + 1)
    return [ev for ev in raw if not (ev.all_day and _SYNC_MARKER_PREFIX in ev.notes)]


def _rank_candidates(
    events: list[CalendarEvent],
    *,
    tz: ZoneInfo,
    reference_now: datetime,
    selected_day: date | None,
) -> list[CalendarEvent]:
    focus_day = selected_day or reference_now.date()

    def sort_key(ev: CalendarEvent) -> tuple[int, float]:
        s = ev.start.astimezone(tz)
        ev_day = s.date()
        if ev_day == focus_day:
            return (0, abs((s - reference_now).total_seconds()))
        if s >= reference_now:
            return (1, (s - reference_now).total_seconds())
        return (2, abs((reference_now - s).total_seconds()))

    return sorted(events, key=sort_key)


def _title_match_score(query_clean: str, ev_title: str) -> float:
    q = re.sub(r"\s+", "", query_clean).lower()
    t = re.sub(r"\s+", "", ev_title).lower()
    if not q or not t:
        return 0.0
    if q == t:
        return 10.0
    if q in t or t in q:
        return 7.0
    q_chars = set(q)
    t_chars = set(t)
    overlap = len(q_chars & t_chars)
    if overlap == 0:
        return 0.0
    return 4.0 * overlap / max(len(q_chars), len(t_chars))


def _match_candidate_rule(
    clause: str,
    ranked: list[CalendarEvent],
    *,
    tz: ZoneInfo,
    reference_now: datetime,
    selected_day: date | None,
) -> CalendarEvent | None:
    if not ranked:
        return None
    has_date_cue = bool(_DATE_MENTION_RE.search(clause))
    cleaned_clause = _FILLER_WORDS_RE.sub(" ", clause).strip()
    parsed_hint = _parse_chinese_schedule(
        cleaned_clause or clause,
        reference_now=reference_now,
        default_minutes=None,
    )
    hint_title = _FILLER_WORDS_RE.sub("", parsed_hint.title).strip(" ，,。；;：:")
    focus_day = selected_day or reference_now.date()

    best: CalendarEvent | None = None
    best_score = 0.0
    for idx, ev in enumerate(ranked):
        s_local = ev.start.astimezone(tz)
        ev_day = s_local.date()
        title_score = _title_match_score(hint_title, ev.title)
        date_score = 0.0
        time_score = 0.0

        if has_date_cue:
            date_score = 3.5 if ev_day == parsed_hint.day else -2.0
        elif ev_day == focus_day:
            date_score = 1.2

        if not parsed_hint.all_day and parsed_hint.start_time and not ev.all_day:
            ev_hm = s_local.strftime("%H:%M")
            if ev_hm == parsed_hint.start_time:
                time_score = 4.0
            elif ev_hm[:2] == parsed_hint.start_time[:2]:
                time_score = 1.5

        # 至少要命中标题关键词，或同时明确命中日期+时间
        if title_score < 1.5 and not (has_date_cue and date_score > 0 and time_score >= 4.0):
            continue

        # 轻微偏向排名靠前（当前选中日期 / 最近一场）
        total = title_score + date_score + time_score - idx * 0.05
        if total > best_score:
            best_score = total
            best = ev

    return best


def _parse_action_with_llm(
    raw: str,
    *,
    ranked: list[CalendarEvent],
    tz: ZoneInfo,
    reference_now: datetime,
    selected_day: date | None,
    llm: Llm,
) -> ParsedCalendarAction | None:
    wd = _WEEKDAY_NAMES_ZH[reference_now.weekday()]
    focus_day = (selected_day or reference_now.date()).isoformat()
    cand_slice = ranked[:40]
    cand_lines = []
    for idx, ev in enumerate(cand_slice):
        s_local = ev.start.astimezone(tz)
        t_label = _event_time_label(ev, tz)
        loc = f" @{ev.location}" if ev.location else ""
        cand_lines.append(
            f"[{idx}] {s_local.date().isoformat()} | {t_label} | {ev.title}{loc} | ({ev.calendar})"
        )
    cand_block = "\n".join(cand_lines) if cand_lines else "（当前窗口内无日程）"

    prompt = (
        f"当前本地时间：{reference_now.strftime('%Y-%m-%d %H:%M')}（{wd}），"
        f"用户正在查看的日期：{focus_day}。\n"
        f"最近候选日程（已按当前日期与最近场次排序）：\n{cand_block}\n\n"
        f"用户输入：{raw}\n\n"
        f"请判断意图是新增(add)、修改(update)还是删除(delete)，输出严格 JSON：\n"
        f'- "action": "add" | "update" | "delete"\n'
        f'- "target_index": 整数（仅当 action 为 update/delete 时必填，指向候选日程编号；'
        f"若有多个同名优先选当前日期或最近一场；找不到则填 null；add 时填 null）\n"
        f'- "date": "YYYY-MM-DD"（新日期；update 若未改日期填原日期；delete 填原日期）\n'
        f'- "title": string（新标题；update 若未改标题填原标题；delete 填原标题）\n'
        f'- "all_day": boolean（add 未提具体几点时为 true；'
        f"update 若未改时间或明确时间不变，必须保持原事件的 all_day，不要改成 true）\n"
        f'- "start_time": "HH:MM"（24小时制；update 若未改时间必须填原事件的开始时间；'
        f'仅当 all_day 为 true 时填 ""）\n'
        f'- "end_time": "HH:MM"（update 若未改时间必须保持原事件的结束时间；'
        f'若是新设时间且未说明结束时间或时长则填 ""，表示纯时间点；all_day 为 true 时填 ""）\n'
        f'- "location": string（新地点；update 若未提地点保持原地点；没有则填 ""）\n'
    )
    data = llm.complete_json("calendar_action", prompt)
    if not isinstance(data, dict):
        return None

    action = str(data.get("action") or "").strip().lower()
    if action not in {"add", "update", "delete"}:
        return None

    if action == "add":
        title = str(data.get("title") or "").strip()
        if not title:
            return None
        date_raw = str(data.get("date") or "").strip()
        try:
            day = (
                date.fromisoformat(date_raw)
                if _ISO_DATE_RE.match(date_raw)
                else reference_now.date()
            )
        except ValueError:
            return None
        all_day = bool(data.get("all_day"))
        start_time = "" if all_day else str(data.get("start_time") or "").strip()
        end_time = "" if all_day else str(data.get("end_time") or "").strip()
        if not all_day and not _HHMM_RE.match(start_time):
            all_day, start_time, end_time = True, "", ""
        if end_time and (not _HHMM_RE.match(end_time) or end_time <= start_time):
            end_time = ""
        return ParsedCalendarAction(
            action="add",
            day=day,
            title=title,
            start_time=start_time,
            end_time=end_time,
            all_day=all_day,
            location=str(data.get("location") or "").strip(),
            source="llm",
        )

    raw_idx = data.get("target_index")
    if not isinstance(raw_idx, int) or not (0 <= raw_idx < len(cand_slice)):
        raise ValueError("未在最近日程里找到对应的事件，请补充日期或标题关键词")

    target = cand_slice[raw_idx]
    t_start = target.start.astimezone(tz)
    t_day = t_start.date()
    t_label = _event_time_label(target, tz)

    if action == "delete":
        return ParsedCalendarAction(
            action="delete",
            day=t_day,
            title=target.title,
            start_time="" if target.all_day else t_start.strftime("%H:%M"),
            end_time=(
                ""
                if target.all_day or target.end <= target.start
                else target.end.astimezone(tz).strftime("%H:%M")
            ),
            all_day=target.all_day,
            location=target.location,
            event_id=target.id,
            target_day=t_day,
            target_title=target.title,
            target_time_label=t_label,
            target_calendar=target.calendar,
            source="llm",
        )

    # action == "update"
    date_raw = str(data.get("date") or "").strip()
    try:
        new_day = date.fromisoformat(date_raw) if _ISO_DATE_RE.match(date_raw) else t_day
    except ValueError:
        new_day = t_day
    new_title = str(data.get("title") or "").strip() or target.title
    orig_start = "" if target.all_day else t_start.strftime("%H:%M")
    orig_end = (
        ""
        if target.all_day or target.end <= target.start
        else target.end.astimezone(tz).strftime("%H:%M")
    )
    new_all_day = bool(data.get("all_day"))
    new_start = "" if new_all_day else str(data.get("start_time") or "").strip()
    new_end = "" if new_all_day else str(data.get("end_time") or "").strip()
    if not new_all_day and not _HHMM_RE.match(new_start):
        new_all_day, new_start, new_end = True, "", ""
    # 原事件为具体时间点/时段时，除非用户明确说改成全天，否则保留原时间，防止误抹成全天
    if new_all_day and not target.all_day and not re.search(r"(全天|整天)", raw):
        new_all_day, new_start, new_end = False, orig_start, orig_end
    if new_end and (not _HHMM_RE.match(new_end) or new_end <= new_start):
        new_end = ""
    raw_loc = data.get("location")
    new_loc = str(raw_loc if raw_loc is not None else target.location).strip()

    return ParsedCalendarAction(
        action="update",
        day=new_day,
        title=new_title,
        start_time=new_start,
        end_time=new_end,
        all_day=new_all_day,
        location=new_loc,
        event_id=target.id,
        target_day=t_day,
        target_title=target.title,
        target_time_label=t_label,
        target_calendar=target.calendar,
        source="llm",
    )


def parse_natural_calendar_action(
    raw: str,
    *,
    reference_now: datetime,
    selected_day: date | None = None,
    existing_events: list[CalendarEvent] | tuple[CalendarEvent, ...] = (),
    llm: Llm | None = None,
) -> ParsedCalendarAction:
    """自然语言解析日历增/改/删意图，含纯时间点逻辑与本地规则降级。"""
    text = raw.strip()
    if not text:
        raise ValueError("日程内容不能为空")

    tz = reference_now.tzinfo
    assert isinstance(tz, ZoneInfo)
    is_delete = bool(_DELETE_INTENT_RE.search(text))
    is_update = (not is_delete) and bool(_UPDATE_INTENT_RE.search(text))

    # 纯新增：直接复用 parse_natural_schedule（快速通道 + LLM 增强）
    if not is_delete and not is_update:
        parsed = parse_natural_schedule(
            text,
            reference_now=reference_now,
            default_minutes=None,
            llm=llm,
        )
        return ParsedCalendarAction(
            action="add",
            day=parsed.day,
            title=parsed.title,
            start_time=parsed.start_time,
            end_time=parsed.end_time,
            all_day=parsed.all_day,
            location=parsed.location,
            source=parsed.source,
        )

    ranked = _rank_candidates(
        list(existing_events),
        tz=tz,
        reference_now=reference_now,
        selected_day=selected_day,
    )
    if not ranked:
        raise ValueError("最近日程为空，没有可修改或删除的事件")

    if llm is not None and llm.available:
        llm_res = _parse_action_with_llm(
            text,
            ranked=ranked,
            tz=tz,
            reference_now=reference_now,
            selected_day=selected_day,
            llm=llm,
        )
        if llm_res is not None:
            return llm_res

    # 本地确定性规则降级
    if is_delete:
        target = _match_candidate_rule(
            text,
            ranked,
            tz=tz,
            reference_now=reference_now,
            selected_day=selected_day,
        )
        if target is None:
            raise ValueError("未在最近日程里找到要删除的事件，请补充日期或标题关键词")
        t_start = target.start.astimezone(tz)
        return ParsedCalendarAction(
            action="delete",
            day=t_start.date(),
            title=target.title,
            start_time="" if target.all_day else t_start.strftime("%H:%M"),
            end_time=(
                ""
                if target.all_day or target.end <= target.start
                else target.end.astimezone(tz).strftime("%H:%M")
            ),
            all_day=target.all_day,
            location=target.location,
            event_id=target.id,
            target_day=t_start.date(),
            target_title=target.title,
            target_time_label=_event_time_label(target, tz),
            target_calendar=target.calendar,
            source="rule",
        )

    # 本地规则解析修改：「把<旧事件> 改到/改成/改名为 <新内容>」
    m_split = _UPDATE_SPLIT_RE.search(text)
    if not m_split:
        raise ValueError("请说明要怎么修改，例如「把今天的组会改到明天下午4点」")
    op_word = m_split.group(0)
    left_clause = text[: m_split.start()].strip()
    right_clause = text[m_split.end() :].strip()
    if not right_clause:
        raise ValueError("请说明修改后的时间或标题")

    target = _match_candidate_rule(
        left_clause or text,
        ranked,
        tz=tz,
        reference_now=reference_now,
        selected_day=selected_day,
    )
    if target is None:
        raise ValueError("未在最近日程里找到要修改的事件，请补充日期或标题关键词")

    t_start = target.start.astimezone(tz)
    t_day = t_start.date()
    orig_start = "" if target.all_day else t_start.strftime("%H:%M")
    orig_end = (
        ""
        if target.all_day or target.end <= target.start
        else target.end.astimezone(tz).strftime("%H:%M")
    )

    if "改名" in op_word:
        new_title = right_clause.strip(" 「」\"'《》，,。；;：:") or target.title
        return ParsedCalendarAction(
            action="update",
            day=t_day,
            title=new_title,
            start_time=orig_start,
            end_time=orig_end,
            all_day=target.all_day,
            location=target.location,
            event_id=target.id,
            target_day=t_day,
            target_title=target.title,
            target_time_label=_event_time_label(target, tz),
            target_calendar=target.calendar,
            source="rule",
        )

    if any(k in op_word for k in ("地点", "地方", "位置", "地址")):
        new_loc = right_clause.strip(" 「」\"'《》，,。；;：:@") or target.location
        return ParsedCalendarAction(
            action="update",
            day=t_day,
            title=target.title,
            start_time=orig_start,
            end_time=orig_end,
            all_day=target.all_day,
            location=new_loc,
            event_id=target.id,
            target_day=t_day,
            target_title=target.title,
            target_time_label=_event_time_label(target, tz),
            target_calendar=target.calendar,
            source="rule",
        )

    new_parsed = _parse_chinese_schedule(
        right_clause,
        reference_now=reference_now,
        default_minutes=None,
    )
    has_new_date = bool(_DATE_MENTION_RE.search(right_clause))
    new_day = new_parsed.day if has_new_date else t_day
    if not new_parsed.all_day:
        new_all_day = False
        new_start = new_parsed.start_time
        new_end = new_parsed.end_time
    elif "全天" in right_clause:
        new_all_day, new_start, new_end = True, "", ""
    else:
        new_all_day, new_start, new_end = target.all_day, orig_start, orig_end

    # 如果新子句里还有明确的新标题（去除了时间/日期/地点后），且不是纯时间句，则更新标题
    residual = _FILLER_WORDS_RE.sub("", new_parsed.title).strip(" ，,。；;：:全天")
    new_title = target.title
    if residual and residual != right_clause.strip() and not _NL_CUE_RE.fullmatch(residual):
        new_title = residual
    elif (
        not has_new_date
        and new_parsed.all_day
        and "全天" not in right_clause
        and not new_parsed.location
    ):
        new_title = right_clause.strip(" 「」\"'") or target.title

    new_loc = new_parsed.location or target.location
    return ParsedCalendarAction(
        action="update",
        day=new_day,
        title=new_title,
        start_time=new_start,
        end_time=new_end,
        all_day=new_all_day,
        location=new_loc,
        event_id=target.id,
        target_day=t_day,
        target_title=target.title,
        target_time_label=_event_time_label(target, tz),
        target_calendar=target.calendar,
        source="rule",
    )


def apply_calendar_action(
    settings: Settings,
    act: ParsedCalendarAction,
    *,
    store: CalendarStore | None = None,
    calendar_name: str = "",
) -> dict[str, Any]:
    """执行已确认的日历增 / 改 / 删操作。"""
    backend = store or MacOSCalendarStore(settings)
    if act.action == "add":
        saved = add_parsed_event(
            settings,
            ParsedSchedule(
                day=act.day,
                title=act.title,
                start_time=act.start_time,
                end_time=act.end_time,
                all_day=act.all_day,
                location=act.location,
                source=act.source,
            ),
            store=backend,
            calendar_name=calendar_name,
        )
        return {
            "action": "add",
            "id": saved.id,
            "date": act.day.isoformat(),
            "title": saved.title,
            "all_day": saved.all_day,
            "calendar": saved.calendar,
            "location": saved.location,
        }
    if act.action == "update":
        if not act.event_id:
            raise ValueError("缺少待修改事件的 ID")
        saved = backend.update_event(
            event_id=act.event_id,
            occurrence_day=act.target_day,
            title=act.title,
            day=act.day,
            start_time=act.start_time,
            end_time=act.end_time,
            all_day=act.all_day,
            location=act.location,
        )
        return {
            "action": "update",
            "id": saved.id,
            "date": act.day.isoformat(),
            "title": saved.title,
            "all_day": saved.all_day,
            "calendar": saved.calendar,
            "location": saved.location,
        }
    if act.action == "delete":
        if not act.event_id:
            raise ValueError("缺少待删除事件的 ID")
        backend.delete_event(
            event_id=act.event_id,
            occurrence_day=act.target_day or act.day,
        )
        return {
            "action": "delete",
            "id": act.event_id,
            "date": (act.target_day or act.day).isoformat(),
            "title": act.target_title or act.title,
            "calendar": act.target_calendar,
        }
    raise ValueError(f"不支持的日历操作：{act.action}")
