from __future__ import annotations

import json
import subprocess
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from your_assistant.db import connect, migrate
from your_assistant.eink import build_snapshot, load_state, snapshot_hash, state_path, sync_eink
from your_assistant.mail import MailRepository
from your_assistant.models import Category, Classification, Importance, MailMessage, Notify
from your_assistant.tasks import Task, TaskDay, day_path, write_tasks


def _seed_mail(settings, day: date) -> None:
    conn = connect(settings.db_path)
    migrate(conn)
    repo = MailRepository(conn)
    dt = datetime(day.year, day.month, day.day, 9, 30, tzinfo=UTC)
    repo.insert(
        MailMessage(
            message_id="<m1@test>",
            thread_key="t1",
            subject="导师：请更新 VLA 实验表格",
            sender="advisor@example.edu",
            recipients=("me@example.edu",),
            sent_at=dt,
            body_text="hi",
            uid=1,
            server_unseen=True,
        ),
        is_new=True,
        classification=Classification(
            importance=Importance.CRITICAL,
            category=Category.PAPER_ADVISOR,
            notify=Notify.IMMEDIATE,
        ),
    )
    repo.insert(
        MailMessage(
            message_id="<m2@test>",
            thread_key="t2",
            subject="普通通知",
            sender="news@example.edu",
            recipients=("me@example.edu",),
            sent_at=dt,
            body_text="hello",
            uid=2,
            server_unseen=False,
        ),
        is_new=False,
        classification=Classification(
            importance=Importance.NORMAL,
            category=Category.OTHER,
            notify=Notify.NONE,
        ),
    )
    conn.close()


def test_build_snapshot_collects_tasks_mail_review_and_events(settings):
    day = date(2026, 12, 2)
    settings.ensure_dirs()
    write_tasks(
        day_path(settings.vault_dir, day.isoformat()),
        TaskDay(
            day=day.isoformat(),
            tasks=[
                Task(title="联调墨水屏", done=True, minutes=25),
                Task(title="跑 VLA benchmark", done=False, minutes=60),
            ],
        ),
    )
    reviews = settings.vault_dir / "reviews"
    reviews.mkdir(parents=True, exist_ok=True)
    (reviews / "2026-12-01.md").write_text(
        "# 2026-12-01 每日复盘\n\n**一句话**：墨水屏刷机打通。\n",
        encoding="utf-8",
    )
    _seed_mail(settings, day)

    snap = build_snapshot(
        settings,
        day=day,
        calendar_events=[
            {"time": "10:30", "title": "组会", "location": "204", "highlight": True},
        ],
        weather={"temp": 11, "low": 6, "high": 14, "desc": "多云", "icon": "cloud"},
    )
    assert snap["date"] == "2026-12-02"
    assert snap["weather"]["temp"] == 11
    assert len(snap["events"]) == 1
    assert len(snap["tasks"]) == 2
    assert snap["tasks"][0]["done"] is True
    assert snap["mail"]["today_count"] == 2
    assert snap["mail"]["unread_count"] == 1
    assert snap["mail"]["items"][0]["tag"] == "重要"
    assert snap["review"] == {
        "label": "昨日总结",
        "date": "2026-12-01",
        "summary": "墨水屏刷机打通。",
    }


def test_build_snapshot_handles_empty_state_gracefully(settings):
    snap = build_snapshot(
        replace(settings, calendar_enabled=False),
        day=date(2026, 12, 2),
        weather=None,
    )
    assert snap["events"] == []
    assert snap["tasks"] == []
    assert snap["mail"]["today_count"] == 0
    assert snap["review"]["summary"] == ""


def test_build_snapshot_task_badges_cover_all_timer_states(settings):
    day = date(2026, 12, 7)
    now = datetime(2026, 12, 7, 16, 48, 0, tzinfo=UTC)
    cfg = replace(settings, calendar_enabled=False)
    cfg.ensure_dirs()
    write_tasks(
        day_path(cfg.vault_dir, day.isoformat()),
        TaskDay(
            day=day.isoformat(),
            tasks=[
                # 1. 未开始
                Task(title="未开始任务", done=False, minutes=60, spent=0),
                # 2. 倒计时进行中（已跑 25m，剩 35m）
                Task(
                    title="倒计时进行中",
                    done=False,
                    minutes=60,
                    spent=0,
                    started_at=now - timedelta(minutes=25),
                    counting_up=False,
                ),
                # 3. 倒计时暂停（已跑 25m，剩 35m）
                Task(title="倒计时暂停", done=False, minutes=60, spent=25 * 60),
                # 4. 正计时进行中（已 60m + 15m = 1h15m）
                Task(
                    title="正计时进行中",
                    done=False,
                    minutes=60,
                    spent=3600,
                    started_at=now - timedelta(minutes=15),
                    counting_up=True,
                ),
                # 5. 正计时暂停（已 75m）
                Task(title="正计时暂停", done=False, minutes=60, spent=75 * 60),
                # 6. 已完成且有超额计时（7625s = 127m -> 用2h7m）
                Task(title="已完成有计时", done=True, minutes=60, spent=7625),
                # 7. 已完成且计时不足 1 分钟（9s -> 用1m）
                Task(title="已完成短计时", done=True, minutes=60, spent=9),
                # 8. 已完成但未计时（spent=0 -> 不显示右侧框）
                Task(title="已完成未计时", done=True, minutes=60, spent=0),
            ],
        ),
    )

    snap = build_snapshot(cfg, day=day, now=now, weather=None)
    by_title = {t["title"]: t for t in snap["tasks"]}

    assert by_title["未开始任务"]["badge"] == "剩60m"
    assert by_title["未开始任务"]["urgent"] is False

    assert by_title["倒计时进行中"]["badge"] == "剩35m"
    assert by_title["倒计时进行中"]["urgent"] is True
    assert by_title["倒计时进行中"]["remaining_minutes"] == 35

    assert by_title["倒计时暂停"]["badge"] == "剩35m"
    assert by_title["倒计时暂停"]["urgent"] is False
    assert by_title["倒计时暂停"]["remaining_minutes"] == 35

    assert by_title["正计时进行中"]["badge"] == "已1h15m"
    assert by_title["正计时进行中"]["urgent"] is True
    assert by_title["正计时进行中"]["counting_up"] is True
    assert by_title["正计时进行中"]["spent_minutes"] == 75

    assert by_title["正计时暂停"]["badge"] == "已1h15m"
    assert by_title["正计时暂停"]["urgent"] is False
    assert by_title["正计时暂停"]["spent_minutes"] == 75

    assert by_title["已完成有计时"]["badge"] == "用2h7m"
    assert by_title["已完成有计时"]["urgent"] is False
    assert by_title["已完成有计时"]["spent_minutes"] == 127

    assert by_title["已完成短计时"]["badge"] == "用1m"
    assert by_title["已完成短计时"]["spent_minutes"] == 1

    assert by_title["已完成未计时"]["badge"] == ""
    assert by_title["已完成未计时"]["spent_minutes"] == 0

    # Hash stability: 15s later inside the same minute doesn't churn; 2m later updates hash
    snap_same_min = build_snapshot(cfg, day=day, now=now + timedelta(seconds=15), weather=None)
    assert snapshot_hash(snap_same_min) == snapshot_hash(snap)

    snap_later = build_snapshot(cfg, day=day, now=now + timedelta(minutes=2), weather=None)
    assert snapshot_hash(snap_later) != snapshot_hash(snap)
    later_by_title = {t["title"]: t for t in snap_later["tasks"]}
    assert later_by_title["倒计时进行中"]["badge"] == "剩33m"
    assert later_by_title["正计时进行中"]["badge"] == "已1h17m"


def test_sync_eink_dedup_skips_unchanged_and_retries_on_failure(settings):
    day = date(2026, 12, 2)
    cfg = replace(settings, calendar_enabled=False)
    calls: list[list[str]] = []

    def ok_runner(cmd: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    # 1. Dry-run renders without updating last_hash
    r0 = sync_eink(cfg, push=False, day=day, weather=None, runner=ok_runner)
    assert r0.ok and not r0.pushed and not r0.skipped
    assert "--dry-run" in calls[-1]
    assert load_state(state_path(cfg)).last_hash == ""

    # 2. First push succeeds and stores content hash
    r1 = sync_eink(cfg, push=True, day=day, weather=None, runner=ok_runner)
    assert r1.ok and r1.pushed and not r1.skipped
    assert "--dry-run" not in calls[-1]
    assert load_state(state_path(cfg)).last_hash == r1.content_hash
    assert len(calls) == 2

    # 3. Second push with identical content skips without spawning subprocess
    r2 = sync_eink(cfg, push=True, day=day, weather=None, runner=ok_runner)
    assert r2.ok and not r2.pushed and r2.skipped and r2.reason == "unchanged"
    assert len(calls) == 2

    # 4. Force push bypasses hash cache and forwards --driver-dir / --address
    r3 = sync_eink(
        cfg,
        push=True,
        force=True,
        day=day,
        weather=None,
        address="A4:C1:38:11:22:33",
        runner=ok_runner,
    )
    assert r3.ok and r3.pushed and not r3.skipped
    assert "--driver-dir" in calls[-1]
    assert "--address" in calls[-1] and "A4:C1:38:11:22:33" in calls[-1]
    assert len(calls) == 3

    # 5. Content change + failed push preserves previous hash so next tick retries
    def fail_runner(cmd: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="BLE not found")

    write_tasks(
        day_path(cfg.vault_dir, day.isoformat()),
        TaskDay(day=day.isoformat(), tasks=[Task(title="新任务", minutes=30)]),
    )
    r4 = sync_eink(cfg, push=True, day=day, weather=None, runner=fail_runner)
    assert not r4.ok and not r4.pushed
    assert r4.content_hash != r1.content_hash
    assert load_state(state_path(cfg)).last_hash == r1.content_hash

    # 6. Retry now succeeds with updated hash
    r5 = sync_eink(cfg, push=True, day=day, weather=None, runner=ok_runner)
    assert r5.ok and r5.pushed
    assert load_state(state_path(cfg)).last_hash == r4.content_hash


def test_snapshot_hash_is_stable():
    a = {
        "date": "2026-12-02",
        "tasks": [{"title": "A", "done": False}],
        "weather": None,
        "mail": {"unread_count": 1},
        "review": {"summary": "old"},
    }
    b = {
        "weather": None,
        "tasks": [{"done": False, "title": "A"}],
        "date": "2026-12-02",
        "mail": {"unread_count": 99},
        "review": {"summary": "new"},
    }
    assert snapshot_hash(a) == snapshot_hash(b)
    c = {**a, "events": [{"time": "10:00", "title": "组会"}]}
    d = {**a, "events": [{"time": "10:00-11:00", "title": "组会"}]}
    assert snapshot_hash(c) != snapshot_hash(a)
    assert snapshot_hash(d) != snapshot_hash(c)


def test_real_c2_render_produces_800x480_three_color_png(settings, tmp_path):
    if not (
        settings.eink_python.exists()
        and settings.eink_script.exists()
        and settings.eink_driver_dir.exists()
    ):
        pytest.skip("screen_play renderer not installed on this machine")

    cfg = replace(settings, calendar_enabled=False)
    cfg.ensure_dirs()
    day = date(2026, 12, 2)
    write_tasks(
        day_path(cfg.vault_dir, day.isoformat()),
        TaskDay(
            day=day.isoformat(),
            tasks=[
                Task(title="未开始任务", done=False, minutes=60, spent=0),
                Task(
                    title="正计时中任务",
                    done=False,
                    minutes=60,
                    spent=4500,
                    started_at=datetime(2026, 12, 2, 10, 0, tzinfo=UTC),
                    counting_up=True,
                ),
                Task(title="已完成有计时", done=True, minutes=60, spent=7625),
                Task(title="已完成未计时", done=True, minutes=30, spent=0),
            ],
        ),
    )
    out_png = tmp_path / "c2.png"
    res = sync_eink(
        cfg,
        push=False,
        out_path=out_png,
        day=day,
        calendar_events=[{"time": "10:30", "title": "组会", "location": "204", "highlight": True}],
        weather={"temp": 11, "low": 6, "high": 14, "desc": "多云", "icon": "cloud"},
        battery_mv=2960,
    )
    assert res.ok, res.stderr
    assert out_png.is_file()

    # Verify exact dimensions & 3-color quantization via screen_play's Pillow
    check = subprocess.run(
        [
            str(settings.eink_python),
            "-c",
            (
                "import json, sys; from PIL import Image; "
                "im = Image.open(sys.argv[1]).convert('RGB'); "
                "colors = sorted(set(im.getdata())); "
                "print(json.dumps({'size': list(im.size), 'colors': colors}))"
            ),
            str(out_png),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    info = json.loads(check.stdout)
    assert info["size"] == [800, 480]
    allowed = {(0, 0, 0), (210, 30, 30), (255, 255, 255)}
    assert all(tuple(c) in allowed for c in info["colors"])


def test_scheduler_registers_eink_hourly_job_only_when_enabled(settings):
    from zoneinfo import ZoneInfo

    from your_assistant.worker import build_scheduler

    sched_off = build_scheduler(replace(settings, eink_enabled=False))
    assert sched_off.get_job("eink-sync") is None

    sched_on = build_scheduler(replace(settings, eink_enabled=True))
    job = sched_on.get_job("eink-sync")
    assert job is not None
    assert job.misfire_grace_time == 1800

    tz = ZoneInfo(settings.timezone)
    # 08:30 -> next fire must be 09:00 (not 08:00 or 08:31)
    nxt = job.trigger.get_next_fire_time(None, datetime(2026, 12, 2, 8, 30, tzinfo=tz))
    assert nxt == datetime(2026, 12, 2, 9, 0, tzinfo=tz)
    # 22:01 -> next fire must be 23:00
    nxt_late = job.trigger.get_next_fire_time(None, datetime(2026, 12, 2, 22, 1, tzinfo=tz))
    assert nxt_late == datetime(2026, 12, 2, 23, 0, tzinfo=tz)
    # 23:01 -> skips 00:00..08:00 and resumes at 09:00 next morning
    nxt_morning = job.trigger.get_next_fire_time(None, datetime(2026, 12, 2, 23, 1, tzinfo=tz))
    assert nxt_morning == datetime(2026, 12, 3, 9, 0, tzinfo=tz)
