from __future__ import annotations

import json
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from your_assistant.macos_calendar import (
    CalendarError,
    MacOSCalendarStore,
    ensure_helper_binary,
    list_day_events_for_eink,
    parse_task_schedule,
    sync_tasks_to_calendar,
    task_sync_key,
)
from your_assistant.models import CalendarEvent
from your_assistant.tasks import Task, TaskDay, day_path, write_tasks

TZ = ZoneInfo("Asia/Shanghai")


class _FakeCalendarStore:
    def __init__(self) -> None:
        self.events: dict[str, CalendarEvent] = {}
        self.calls: list[dict] = []

    def list_events(self, day: date, days: int = 1) -> list[CalendarEvent]:
        return list(self.events.values())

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
        self.calls.append(
            {
                "calendar_name": calendar_name,
                "title": title,
                "day": day.isoformat(),
                "start_time": start_time,
                "end_time": end_time,
                "all_day": all_day,
                "location": location,
                "notes": notes,
                "sync_key": sync_key,
            }
        )
        key = sync_key or f"ev:{len(self.events)}"
        sh, sm = (int(p) for p in start_time.split(":")) if start_time else (0, 0)
        eh, em = (int(p) for p in end_time.split(":")) if end_time else (0, 0)
        marker = f"[ya-sync:{sync_key}]" if sync_key else ""
        full_notes = f"{notes}\n{marker}".strip() if marker else notes
        ev = CalendarEvent(
            id=f"id-{key}",
            calendar=calendar_name,
            title=title,
            start=datetime(day.year, day.month, day.day, sh, sm, tzinfo=TZ),
            end=datetime(day.year, day.month, day.day, eh, em, tzinfo=TZ),
            all_day=all_day,
            location=location,
            notes=full_notes,
        )
        self.events[key] = ev
        return ev


def test_parse_task_schedule_extracts_timed_and_all_day():
    assert parse_task_schedule(Task(title="14:00 组会", minutes=60)) == (
        "组会",
        "14:00",
        "15:00",
        False,
    )
    assert parse_task_schedule(Task(title="9:30-11:00 实验讨论", minutes=25)) == (
        "实验讨论",
        "09:30",
        "11:00",
        False,
    )
    assert parse_task_schedule(Task(title="跑 VLA benchmark", minutes=60)) == (
        "跑 VLA benchmark",
        "",
        "",
        True,
    )
    assert parse_task_schedule(Task(title="25:99 非法时间", minutes=25)) == (
        "25:99 非法时间",
        "",
        "",
        True,
    )


def test_sync_tasks_to_calendar_is_idempotent_and_respects_dry_run(settings):
    day = date(2026, 12, 2)
    settings.ensure_dirs()
    write_tasks(
        day_path(settings.vault_dir, day.isoformat()),
        TaskDay(
            day=day.isoformat(),
            tasks=[
                Task(title="10:30 组会", done=False, minutes=60),
                Task(title="联调墨水屏", done=True, minutes=25),
            ],
        ),
    )
    fake = _FakeCalendarStore()

    # Dry-run makes zero writes
    dry = sync_tasks_to_calendar(settings, day, store=fake, dry_run=True)
    assert dry.dry_run is True
    assert len(dry.synced) == 2
    assert fake.calls == []

    # First real sync writes 2 events (1 timed, 1 all-day)
    res1 = sync_tasks_to_calendar(settings, day, store=fake, dry_run=False)
    assert len(res1.synced) == 2
    assert len(fake.events) == 2
    assert fake.calls[0]["all_day"] is False
    assert fake.calls[0]["start_time"] == "10:30"
    assert fake.calls[0]["end_time"] == "11:30"
    assert fake.calls[0]["title"] == "□ 组会"
    assert fake.calls[1]["all_day"] is True
    assert fake.calls[1]["title"] == "✓ 联调墨水屏"

    # Re-running updates in place using the same sync_key without creating duplicates
    res2 = sync_tasks_to_calendar(settings, day, store=fake, dry_run=False)
    assert len(res2.synced) == 2
    assert len(fake.events) == 2
    assert res1.synced[0].sync_key == task_sync_key(day.isoformat(), "10:30 组会")


def test_list_day_events_for_eink_dedups_all_day_tasks_and_highlights_next(settings):
    day = date(2026, 12, 2)
    fake = _FakeCalendarStore()
    # Native timed event (already ended)
    fake.events["e1"] = CalendarEvent(
        id="e1",
        calendar="Work",
        title="晨会",
        start=datetime(2026, 12, 2, 9, 0, tzinfo=TZ),
        end=datetime(2026, 12, 2, 9, 30, tzinfo=TZ),
        all_day=False,
        location="线上",
    )
    # Synced all-day task -> should be hidden from schedule block (already in tasks block)
    fake.events["t1"] = CalendarEvent(
        id="t1",
        calendar="Assistant",
        title="□ 联调墨水屏",
        start=datetime(2026, 12, 2, 0, 0, tzinfo=TZ),
        end=datetime(2026, 12, 2, 0, 0, tzinfo=TZ),
        all_day=True,
        notes="[ya-sync:task:2026-12-02:abcdef1234]",
    )
    # Synced timed task -> should remain in schedule block and be highlighted as next
    fake.events["t2"] = CalendarEvent(
        id="t2",
        calendar="Assistant",
        title="□ 组会",
        start=datetime(2026, 12, 2, 14, 0, tzinfo=TZ),
        end=datetime(2026, 12, 2, 15, 0, tzinfo=TZ),
        all_day=False,
        location="204",
        notes="[ya-sync:task:2026-12-02:1234567890]",
    )

    items = list_day_events_for_eink(
        settings,
        day,
        store=fake,
        now=datetime(2026, 12, 2, 11, 0, tzinfo=TZ),
    )
    assert len(items) == 2
    assert items[0] == {"time": "09:00", "title": "晨会", "location": "线上", "highlight": False}
    assert items[1] == {"time": "14:00", "title": "□ 组会", "location": "204", "highlight": True}


def test_macos_calendar_store_parses_json_and_raises_on_error(settings):
    captured: list[list[str]] = []

    def fake_runner(cmd: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
        captured.append(cmd)
        if cmd[1] == "list":
            payload = [
                {
                    "id": "ev-1",
                    "calendar": "Work",
                    "title": "Seminar",
                    "start": "2026-12-02T15:00:00+08:00",
                    "end": "2026-12-02T16:00:00+08:00",
                    "all_day": False,
                    "location": "报告厅",
                    "notes": "",
                }
            ]
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")
        return subprocess.CompletedProcess(cmd, 2, stdout="", stderr="未获得 macOS 日历访问权限")

    store = MacOSCalendarStore(settings, binary_path=Path("/fake/ya-calendar"), runner=fake_runner)
    events = store.list_events(date(2026, 12, 2))
    assert len(events) == 1
    assert events[0].title == "Seminar"
    assert events[0].location == "报告厅"

    with pytest.raises(CalendarError, match="权限"):
        store.list_calendars()


@pytest.mark.skipif(sys.platform != "darwin", reason="EventKit Swift helper is macOS-only")
def test_swift_eventkit_helper_compiles_cleanly(tmp_path):
    binary = ensure_helper_binary(tmp_path)
    assert binary.is_file()
    # Second call hits cached binary without recompiling
    assert ensure_helper_binary(tmp_path) == binary
