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
    ParsedCalendarAction,
    ParsedSchedule,
    add_day_event,
    add_parsed_event,
    apply_calendar_action,
    build_calendar_view,
    ensure_helper_binary,
    list_day_events_for_eink,
    list_day_events_for_web,
    parse_natural_calendar_action,
    parse_natural_schedule,
    parse_schedule_input,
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
        eh, em = (int(p) for p in end_time.split(":")) if end_time else (sh, sm)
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
        self.calls.append(
            {
                "op": "update",
                "event_id": event_id,
                "occurrence_day": occurrence_day.isoformat() if occurrence_day else "",
                "title": title,
                "day": day.isoformat(),
                "start_time": start_time,
                "end_time": end_time,
                "all_day": all_day,
                "location": location,
            }
        )
        for key, old in list(self.events.items()):
            if old.id == event_id:
                sh, sm = (int(p) for p in start_time.split(":")) if start_time else (0, 0)
                eh, em = (int(p) for p in end_time.split(":")) if end_time else (sh, sm)
                updated = CalendarEvent(
                    id=old.id,
                    calendar=old.calendar,
                    title=title,
                    start=datetime(day.year, day.month, day.day, sh, sm, tzinfo=TZ),
                    end=datetime(day.year, day.month, day.day, eh, em, tzinfo=TZ),
                    all_day=all_day,
                    location=location,
                    notes=old.notes,
                )
                self.events[key] = updated
                return updated
        raise CalendarError(f"未找到事件 {event_id}")

    def delete_event(
        self,
        *,
        event_id: str,
        occurrence_day: date | None = None,
    ) -> bool:
        self.calls.append(
            {
                "op": "delete",
                "event_id": event_id,
                "occurrence_day": occurrence_day.isoformat() if occurrence_day else "",
            }
        )
        for key, old in list(self.events.items()):
            if old.id == event_id:
                del self.events[key]
                return True
        raise CalendarError(f"未找到事件 {event_id}")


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
    day = date(2026, 12, 3)
    fake = _FakeCalendarStore()
    # Two native all-day events -> merged into 1 row separated by "；" and always highlighted
    fake.events["a1"] = CalendarEvent(
        id="a1",
        calendar="个人",
        title="还书",
        start=datetime(2026, 12, 3, 0, 0, tzinfo=TZ),
        end=datetime(2026, 12, 3, 0, 0, tzinfo=TZ),
        all_day=True,
    )
    fake.events["a2"] = CalendarEvent(
        id="a2",
        calendar="个人",
        title="体检",
        start=datetime(2026, 12, 3, 0, 0, tzinfo=TZ),
        end=datetime(2026, 12, 3, 0, 0, tzinfo=TZ),
        all_day=True,
    )
    # Synced all-day task -> hidden
    fake.events["t1"] = CalendarEvent(
        id="t1",
        calendar="Assistant",
        title="□ 联调墨水屏",
        start=datetime(2026, 12, 3, 0, 0, tzinfo=TZ),
        end=datetime(2026, 12, 3, 0, 0, tzinfo=TZ),
        all_day=True,
        notes="[ya-sync:task:2026-12-03:abcdef1234]",
    )
    # Timed range event at 11:00-17:00
    fake.events["e1"] = CalendarEvent(
        id="e1",
        calendar="个人",
        title="骑车",
        start=datetime(2026, 12, 3, 11, 0, tzinfo=TZ),
        end=datetime(2026, 12, 3, 17, 0, tzinfo=TZ),
        all_day=False,
    )
    # Point-in-time event at 20:00
    fake.events["e2"] = CalendarEvent(
        id="e2",
        calendar="个人",
        title="健身有氧",
        start=datetime(2026, 12, 3, 20, 0, tzinfo=TZ),
        end=datetime(2026, 12, 3, 20, 0, tzinfo=TZ),
        all_day=False,
    )

    # 00:05 -> only merged all-day is highlighted
    at_00 = list_day_events_for_eink(
        settings, day, store=fake, now=datetime(2026, 12, 3, 0, 5, tzinfo=TZ)
    )
    assert at_00 == [
        {"time": "全天", "title": "体检；还书", "location": "", "highlight": True},
        {"time": "11:00-17:00", "title": "骑车", "location": "", "highlight": False},
        {"time": "20:00", "title": "健身有氧", "location": "", "highlight": False},
    ]

    # 11:00 exact -> all-day + 11:00 骑车 highlighted, 20:00 still False
    at_11 = list_day_events_for_eink(
        settings, day, store=fake, now=datetime(2026, 12, 3, 11, 0, tzinfo=TZ)
    )
    assert [ev["highlight"] for ev in at_11] == [True, True, False]

    # 20:00 exact -> all highlighted
    at_20 = list_day_events_for_eink(
        settings, day, store=fake, now=datetime(2026, 12, 3, 20, 0, tzinfo=TZ)
    )
    assert [ev["highlight"] for ev in at_20] == [True, True, True]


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


def test_parse_schedule_input_handles_timed_range_chinese_colon_and_all_day():
    assert parse_schedule_input("14:00 组会") == ("组会", "14:00", "", False)
    assert parse_schedule_input("14:00 组会", default_minutes=30) == (
        "组会",
        "14:00",
        "14:30",
        False,
    )
    assert parse_schedule_input("14:00-15:30 评审") == ("评审", "14:00", "15:30", False)
    assert parse_schedule_input("9：30～10：15 牙医") == ("牙医", "09:30", "10:15", False)
    assert parse_schedule_input("取快递") == ("取快递", "", "", True)
    assert parse_schedule_input("23:50 睡前阅读") == ("睡前阅读", "23:50", "", False)
    with pytest.raises(ValueError, match="不能为空"):
        parse_schedule_input("   ")


def test_add_day_event_and_list_day_events_for_web(settings):
    day = date(2026, 12, 2)
    fake = _FakeCalendarStore()
    # Add out of order: timed afternoon, all-day, point-in-time morning, plus a synced all-day task
    add_day_event(settings, day, "14:00-15:30 论文评审", store=fake)
    add_day_event(settings, day, "交实验报告", store=fake)
    add_day_event(settings, day, "09:00 晨会", store=fake)
    fake.events["synced-task"] = CalendarEvent(
        id="t-1",
        calendar="Assistant",
        title="□ 不应重复出现的待办",
        start=datetime(2026, 12, 2, 0, 0, tzinfo=TZ),
        end=datetime(2026, 12, 2, 0, 0, tzinfo=TZ),
        all_day=True,
        notes="[ya-sync:task:2026-12-02:deadbeef00]",
    )

    assert len(fake.calls) == 3
    assert fake.calls[0]["calendar_name"] == settings.calendar_name
    assert fake.calls[0]["start_time"] == "14:00"
    assert fake.calls[0]["end_time"] == "15:30"
    assert fake.calls[1]["all_day"] is True
    assert fake.calls[2]["start_time"] == "09:00"
    assert fake.calls[2]["end_time"] == ""

    # At 13:30: all-day first, 09:00 point-in-time past, 14:00 next ("30 分钟后", highlighted)
    views = list_day_events_for_web(
        settings,
        day,
        store=fake,
        now=datetime(2026, 12, 2, 13, 30, tzinfo=TZ),
    )
    assert [v["title"] for v in views] == ["交实验报告", "晨会", "论文评审"]
    assert views[0]["time_label"] == "全天"
    assert views[0]["status"] == "all_day"
    assert views[1]["time_label"] == "09:00"
    assert views[1]["status"] == "past"
    assert views[2]["time_label"] == "14:00–15:30"
    assert views[2]["status"] == "next"
    assert views[2]["status_label"] == "30 分钟后"
    assert views[2]["highlight"] is True

    # At 14:15: 论文评审 is live ("进行中", highlighted)
    views_live = list_day_events_for_web(
        settings,
        day,
        store=fake,
        now=datetime(2026, 12, 2, 14, 15, tzinfo=TZ),
    )
    assert views_live[2]["status"] == "live"
    assert views_live[2]["status_label"] == "进行中"
    assert views_live[2]["highlight"] is True


class _StubLlm:
    def __init__(self, payload: dict | None, *, available: bool = True) -> None:
        self._payload = payload
        self._available = available
        self.calls: list[str] = []

    @property
    def available(self) -> bool:
        return self._available

    def complete_json(self, task: str, prompt: str) -> dict | None:
        self.calls.append(prompt)
        return self._payload

    def complete_text(self, task: str, prompt: str) -> str | None:
        return None


def test_parse_natural_schedule_rules_and_llm_fallback():
    # 2026-12-02 is Wednesday
    ref = datetime(2026, 12, 2, 13, 0, tzinfo=TZ)

    # 1) Legacy explicit time & plain title skip LLM
    llm_never = _StubLlm({"date": "2099-01-01", "title": "SHOULD_NOT_BE_USED"})
    p_legacy = parse_natural_schedule("14:00 组会", reference_now=ref, llm=llm_never)
    assert p_legacy == ParsedSchedule(
        day=date(2026, 12, 2),
        title="组会",
        start_time="14:00",
        end_time="",
        all_day=False,
        source="rule",
    )
    p_plain = parse_natural_schedule("取快递", reference_now=ref, llm=llm_never)
    assert p_plain.all_day is True
    assert p_plain.day == date(2026, 12, 2)
    assert p_plain.title == "取快递"
    assert llm_never.calls == []

    # 2) Deterministic Chinese NLP (offline / no LLM)
    p1 = parse_natural_schedule("明天下午3点半开组会一个半小时 @204", reference_now=ref)
    assert p1.day == date(2026, 12, 3)
    assert p1.start_time == "15:30"
    assert p1.end_time == "17:00"
    assert p1.all_day is False
    assert p1.location == "204"
    assert "组会" in p1.title

    p2 = parse_natural_schedule("今晚8点到9点半跑步", reference_now=ref)
    assert p2.day == date(2026, 12, 2)
    assert p2.start_time == "20:00"
    assert p2.end_time == "21:30"
    assert p2.title == "跑步"

    # 未提结束时间与时长 -> 纯时间点（end_time == ""）
    p3 = parse_natural_schedule("周五上午10点交报告", reference_now=ref)
    assert p3.day == date(2026, 12, 4)
    assert p3.start_time == "10:00"
    assert p3.end_time == ""
    assert p3.title == "交报告"

    p4 = parse_natural_schedule("半小时后给导师发邮件", reference_now=ref)
    assert p4.day == date(2026, 12, 2)
    assert p4.start_time == "13:30"
    assert p4.end_time == ""
    assert p4.title == "给导师发邮件"

    p5 = parse_natural_schedule("12月5号体检", reference_now=ref)
    assert p5.day == date(2026, 12, 5)
    assert p5.all_day is True
    assert p5.title == "体检"

    # 3) LLM succeeds on natural language (including point-in-time)
    llm_ok = _StubLlm(
        {
            "date": "2026-12-03",
            "title": "和师兄讨论论文初稿",
            "all_day": False,
            "start_time": "19:30",
            "end_time": "20:30",
            "location": "咖啡厅",
        }
    )
    p_llm = parse_natural_schedule(
        "明晚七点半在咖啡厅和师兄讨论论文初稿一小时", reference_now=ref, llm=llm_ok
    )
    assert p_llm.source == "llm"
    assert p_llm.day == date(2026, 12, 3)
    assert p_llm.start_time == "19:30"
    assert p_llm.end_time == "20:30"
    assert p_llm.location == "咖啡厅"
    assert len(llm_ok.calls) == 1

    # 4) LLM returns None -> falls back cleanly to Chinese rule parser (point-in-time)
    llm_fail = _StubLlm(None)
    p_fb = parse_natural_schedule("明天上午9点半开会", reference_now=ref, llm=llm_fail)
    assert p_fb.source == "rule"
    assert p_fb.day == date(2026, 12, 3)
    assert p_fb.start_time == "09:30"
    assert p_fb.end_time == ""


def test_build_calendar_view_mini_month_timeline_and_overlaps(settings):
    today = date(2026, 12, 2)
    now = datetime(2026, 12, 2, 14, 15, tzinfo=TZ)
    fake = _FakeCalendarStore()
    add_parsed_event(
        settings,
        ParsedSchedule(day=today, title="体检日", all_day=True),
        store=fake,
        calendar_name="个人",
    )
    add_parsed_event(
        settings,
        ParsedSchedule(
            day=today,
            title="组会",
            start_time="14:00",
            end_time="15:00",
            all_day=False,
            location="204",
        ),
        store=fake,
        calendar_name="工作",
    )
    add_parsed_event(
        settings,
        ParsedSchedule(
            day=today,
            title="重叠的面试",
            start_time="14:30",
            end_time="15:30",
            all_day=False,
        ),
        store=fake,
        calendar_name="Assistant",
    )
    add_parsed_event(
        settings,
        ParsedSchedule(
            day=date(2026, 12, 5),
            title="周六聚餐",
            start_time="18:00",
            end_time="20:00",
            all_day=False,
        ),
        store=fake,
        calendar_name="个人",
    )

    view = build_calendar_view(settings, today, store=fake, now=now)
    assert view["is_today"] is True
    assert view["now_line"] is not None
    assert view["now_line"]["label"] == "14:15"
    assert len(view["all_day_events"]) == 1
    assert view["all_day_events"][0]["title"] == "体检日"
    assert len(view["timed_events"]) == 2
    # Two overlapping events share a 2-column cluster
    assert view["timed_events"][0]["cols"] == 2
    assert view["timed_events"][1]["cols"] == 2
    assert view["timed_events"][0]["left_pct"] == 0.0
    assert view["timed_events"][1]["left_pct"] == 50.0
    assert view["timed_events"][0]["status"] == "live"

    # Mini-month marks both Dec 2 and Dec 5 as having events
    flat_days = {cell["iso"]: cell for week in view["month_weeks"] for cell in week}
    assert flat_days["2026-12-02"]["has_events"] is True
    assert flat_days["2026-12-02"]["is_today"] is True
    assert flat_days["2026-12-05"]["has_events"] is True
    assert flat_days["2026-12-03"]["has_events"] is False

    # Viewing another day omits now_line and shows Dec 5's event
    view_other = build_calendar_view(settings, date(2026, 12, 5), store=fake, now=now)
    assert view_other["is_today"] is False
    assert view_other["now_line"] is None
    assert [e["title"] for e in view_other["timed_events"]] == ["周六聚餐"]


def test_parse_and_apply_natural_update_and_delete_actions(settings):
    ref = datetime(2026, 12, 2, 10, 0, tzinfo=TZ)
    fake = _FakeCalendarStore()
    ev_today = add_parsed_event(
        settings,
        ParsedSchedule(
            day=date(2026, 12, 2),
            title="组会",
            start_time="14:00",
            end_time="",
            all_day=False,
            location="204",
        ),
        store=fake,
        calendar_name="工作",
    )
    ev_next_week = add_parsed_event(
        settings,
        ParsedSchedule(
            day=date(2026, 12, 9),
            title="组会",
            start_time="14:00",
            end_time="",
            all_day=False,
        ),
        store=fake,
        calendar_name="工作",
    )
    ev_run = add_parsed_event(
        settings,
        ParsedSchedule(
            day=date(2026, 12, 2),
            title="跑步",
            start_time="20:00",
            end_time="21:00",
            all_day=False,
        ),
        store=fake,
        calendar_name="个人",
    )
    existing = list(fake.events.values())

    # 1) 同名「组会」优先命中当前日期（12月2日），移到明天下午4点（纯时间点）
    act_upd = parse_natural_calendar_action(
        "把组会改到明天下午4点",
        reference_now=ref,
        selected_day=date(2026, 12, 2),
        existing_events=existing,
    )
    assert act_upd.action == "update"
    assert act_upd.event_id == ev_today.id
    assert act_upd.day == date(2026, 12, 3)
    assert act_upd.start_time == "16:00"
    assert act_upd.end_time == ""
    assert act_upd.title == "组会"

    res_upd = apply_calendar_action(settings, act_upd, store=fake)
    assert res_upd["action"] == "update"
    assert res_upd["date"] == "2026-12-03"

    # 2) 改名（保留原时间）
    act_rename = parse_natural_calendar_action(
        "把今晚的跑步改名为夜跑",
        reference_now=ref,
        selected_day=date(2026, 12, 2),
        existing_events=list(fake.events.values()),
    )
    assert act_rename.action == "update"
    assert act_rename.event_id == ev_run.id
    assert act_rename.title == "夜跑"
    assert act_rename.start_time == "20:00"
    assert act_rename.end_time == "21:00"
    apply_calendar_action(settings, act_rename, store=fake)
    assert any(ev.title == "夜跑" for ev in fake.events.values())

    # 3) 删除（规则匹配）
    act_del = parse_natural_calendar_action(
        "取消今晚的夜跑",
        reference_now=ref,
        selected_day=date(2026, 12, 2),
        existing_events=list(fake.events.values()),
    )
    assert act_del.action == "delete"
    assert act_del.event_id == ev_run.id
    apply_calendar_action(settings, act_del, store=fake)
    assert all(ev.id != ev_run.id for ev in fake.events.values())

    # 4) LLM 删除路径 + 未找到报错
    llm_del = _StubLlm(
        {
            "action": "delete",
            "target_index": 0,
            "date": "2026-12-09",
            "title": "组会",
            "all_day": False,
            "start_time": "14:00",
            "end_time": "",
            "location": "",
        }
    )
    act_llm_del = parse_natural_calendar_action(
        "帮我取消下周三的组会",
        reference_now=ref,
        selected_day=date(2026, 12, 9),
        existing_events=[ev_next_week],
        llm=llm_del,
    )
    assert act_llm_del == ParsedCalendarAction(
        action="delete",
        day=date(2026, 12, 9),
        title="组会",
        start_time="14:00",
        end_time="",
        all_day=False,
        location="",
        event_id=ev_next_week.id,
        target_day=date(2026, 12, 9),
        target_title="组会",
        target_time_label="14:00",
        target_calendar="工作",
        source="llm",
    )

    with pytest.raises(ValueError, match="未在最近日程里找到"):
        parse_natural_calendar_action(
            "删除不存在的太空旅行",
            reference_now=ref,
            selected_day=date(2026, 12, 2),
            existing_events=list(fake.events.values()),
        )


def test_update_location_preserves_original_time_and_does_not_misclassify_add(settings):
    ref = datetime(2026, 12, 3, 18, 45, tzinfo=TZ)
    fake = _FakeCalendarStore()
    add_parsed_event(
        settings,
        ParsedSchedule(
            day=date(2026, 12, 4),
            title="健身",
            start_time="11:00",
            end_time="",
            all_day=False,
        ),
        store=fake,
        calendar_name="个人",
    )
    ev_sing = add_parsed_event(
        settings,
        ParsedSchedule(
            day=date(2026, 12, 4),
            title="唱歌",
            start_time="18:00",
            end_time="",
            all_day=False,
            location="KTV",
        ),
        store=fake,
        calendar_name="个人",
    )
    existing = list(fake.events.values())

    # 1) 本地规则路径：「地点改太平洋广场」识别为修改，且保持原 18:00 不变
    act_rule = parse_natural_calendar_action(
        "把明天唱歌的日程，时间保持不变，地点改太平洋广场，",
        reference_now=ref,
        selected_day=date(2026, 12, 4),
        existing_events=existing,
    )
    assert act_rule.action == "update"
    assert act_rule.event_id == ev_sing.id
    assert act_rule.day == date(2026, 12, 4)
    assert act_rule.all_day is False
    assert act_rule.start_time == "18:00"
    assert act_rule.end_time == ""
    assert act_rule.title == "唱歌"
    assert act_rule.location == "太平洋广场"

    # 2) LLM 路径：即便模型误把 all_day 填成 True，也会自动回填原事件时间 18:00
    llm_forgot_time = _StubLlm(
        {
            "action": "update",
            "target_index": 0,
            "date": "2026-12-04",
            "title": "唱歌",
            "all_day": True,
            "start_time": "",
            "end_time": "",
            "location": "太平洋广场",
        }
    )
    act_llm = parse_natural_calendar_action(
        "把明天唱歌的日程，时间保持不变，地点改太平洋广场，",
        reference_now=ref,
        selected_day=date(2026, 12, 4),
        existing_events=[ev_sing],
        llm=llm_forgot_time,
    )
    assert act_llm.action == "update"
    assert act_llm.event_id == ev_sing.id
    assert act_llm.all_day is False
    assert act_llm.start_time == "18:00"
    assert act_llm.location == "太平洋广场"

    # 3) 用户明确说改成全天时，允许变为全天
    llm_all_day = _StubLlm(
        {
            "action": "update",
            "target_index": 0,
            "date": "2026-12-04",
            "title": "唱歌",
            "all_day": True,
            "start_time": "",
            "end_time": "",
            "location": "KTV",
        }
    )
    act_all_day = parse_natural_calendar_action(
        "把明天唱歌改成全天",
        reference_now=ref,
        selected_day=date(2026, 12, 4),
        existing_events=[ev_sing],
        llm=llm_all_day,
    )
    assert act_all_day.action == "update"
    assert act_all_day.all_day is True
    assert act_all_day.start_time == ""

    # 4) 标题里含“改”字的新增请求不能误判为修改
    act_add = parse_natural_calendar_action(
        "明天下午3点改PPT",
        reference_now=ref,
        selected_day=date(2026, 12, 4),
        existing_events=existing,
    )
    assert act_add.action == "add"
    assert act_add.day == date(2026, 12, 4)
    assert act_add.start_time == "15:00"
    assert act_add.title == "改PPT"
