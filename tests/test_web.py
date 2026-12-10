from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from your_assistant.config import load_settings
from your_assistant.db import connect, migrate
from your_assistant.macos_calendar import CalendarError
from your_assistant.mail import MailRepository
from your_assistant.models import (
    CalendarEvent,
    Category,
    Classification,
    Importance,
    MailMessage,
    Notify,
)
from your_assistant.web import create_app

CSRF_RE = re.compile(r'name="csrf" value="([^"]+)"')


class _MemoryCalendarStore:
    def __init__(self, tz_name: str = "Asia/Shanghai") -> None:
        self.tz = ZoneInfo(tz_name)
        self.events: list[CalendarEvent] = []
        self.calls: list[dict] = []

    def list_events(self, day: date, days: int = 1) -> list[CalendarEvent]:
        return list(self.events)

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
        sh, sm = (int(p) for p in start_time.split(":")) if start_time else (0, 0)
        eh, em = (int(p) for p in end_time.split(":")) if end_time else (sh, sm)
        ev = CalendarEvent(
            id=f"ev-{len(self.events) + 1}",
            calendar=calendar_name,
            title=title,
            start=datetime(day.year, day.month, day.day, sh, sm, tzinfo=self.tz),
            end=datetime(day.year, day.month, day.day, eh, em, tzinfo=self.tz),
            all_day=all_day,
            location=location,
            notes=notes,
        )
        self.events.append(ev)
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
        for idx, old in enumerate(self.events):
            if old.id == event_id:
                sh, sm = (int(p) for p in start_time.split(":")) if start_time else (0, 0)
                eh, em = (int(p) for p in end_time.split(":")) if end_time else (sh, sm)
                updated = CalendarEvent(
                    id=old.id,
                    calendar=old.calendar,
                    title=title,
                    start=datetime(day.year, day.month, day.day, sh, sm, tzinfo=self.tz),
                    end=datetime(day.year, day.month, day.day, eh, em, tzinfo=self.tz),
                    all_day=all_day,
                    location=location,
                    notes=old.notes,
                )
                self.events[idx] = updated
                return updated
        raise CalendarError("事件不存在")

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
        for idx, old in enumerate(self.events):
            if old.id == event_id:
                self.events.pop(idx)
                return True
        raise CalendarError("事件不存在")


class _FailingCalendarStore:
    def list_events(self, day: date, days: int = 1) -> list[CalendarEvent]:
        raise CalendarError("未获得 macOS 日历访问权限")

    def upsert_event(self, **kwargs) -> CalendarEvent:
        raise CalendarError("未获得 macOS 日历访问权限")

    def update_event(self, **kwargs) -> CalendarEvent:
        raise CalendarError("未获得 macOS 日历访问权限")

    def delete_event(self, **kwargs) -> bool:
        raise CalendarError("未获得 macOS 日历访问权限")


def message(
    *,
    message_id: str,
    subject: str,
    sender: str,
    body: str,
    importance: Importance = Importance.NORMAL,
    unseen: bool = True,
    uid: int = 1,
) -> MailMessage:
    return MailMessage(
        message_id=message_id,
        thread_key=message_id,
        subject=subject,
        sender=sender,
        recipients=("me@shanghaitech.edu.cn",),
        sent_at=datetime.now(UTC) - timedelta(hours=uid),
        body_text=body,
        account="me@shanghaitech.edu.cn",
        uidvalidity=1,
        uid=uid,
        server_unseen=unseen,
        is_new=True,
    )


@pytest.fixture
def web(settings, monkeypatch):
    monkeypatch.setenv("ASSISTANT_PASSWORD", "test-pass")
    settings = load_settings(env_file=Path("/nonexistent/.env"))
    connection = connect(settings.db_path)
    migrate(connection)
    repo = MailRepository(connection)
    repo.insert(
        message(
            message_id="critical@x",
            subject="论文录用通知",
            sender="导师 <boss@lab.edu.cn>",
            body="祝贺，论文被接收了。",
            importance=Importance.CRITICAL,
            uid=1,
        ),
        is_new=True,
        classification=Classification(
            importance=Importance.CRITICAL,
            category=Category.PAPER_ADVISOR,
            notify=Notify.IMMEDIATE,
            tags=("paper",),
            reason="规则「论文」",
        ),
    )
    repo.insert(
        message(
            message_id="normal@x",
            subject="社团活动",
            sender="club@example.com",
            body="周末有活动。",
            importance=Importance.NORMAL,
            uid=2,
        ),
        is_new=True,
        classification=Classification(
            importance=Importance.NORMAL,
            category=Category.OTHER,
            notify=Notify.NONE,
            tags=("bulk",),
            reason="默认",
        ),
    )
    note = settings.vault_dir / "notes" / "course.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(
        "# 课程通知\n\n报名截止时间为 11 月 20 日，请在教务系统提交材料。\n", encoding="utf-8"
    )
    connection.close()
    cal_store = _MemoryCalendarStore(settings.timezone)
    client = TestClient(create_app(settings, calendar_store=cal_store))
    client.calendar_store = cal_store  # type: ignore[attr-defined]
    return client, settings


def login(client: TestClient) -> None:
    response = client.post("/login", data={"password": "test-pass"}, follow_redirects=False)
    assert response.status_code == 303


def csrf_of(client: TestClient) -> str:
    page = client.get("/")
    match = CSRF_RE.search(page.text)
    assert match, "页面里应该有 CSRF token"
    return match.group(1)


def test_login_is_required_and_wrong_password_is_rejected(web):
    client, _ = web
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/login"

    wrong = client.post("/login", data={"password": "nope"}, follow_redirects=False)
    assert wrong.status_code == 401

    login(client)
    assert client.get("/").status_code == 200
    assert "今天收到" in client.get("/").text


def test_key_link_logs_in_without_password(web):
    client, _ = web
    response = client.get("/login?key=test-pass", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    assert client.get("/").status_code == 200


def test_wrong_key_is_rejected(web):
    client, _ = web
    response = client.get("/login?key=not-the-key")
    assert response.status_code == 401
    assert "key 不正确" in response.text


def test_api_accepts_bearer_key(web):
    client, _ = web
    response = client.get("/api/v1/mail", headers={"Authorization": "Bearer test-pass"})
    assert response.status_code == 200
    assert isinstance(response.json(), list)


def test_ack_requires_csrf_and_is_local_only(web):
    client, settings = web
    login(client)
    page = client.get("/mail?view=unread")
    assert "论文录用通知" in page.text

    missing = client.post("/mail/1/ack", data={}, follow_redirects=False)
    assert missing.status_code == 400

    acked = client.post("/mail/1/ack", data={"csrf": csrf_of(client)}, follow_redirects=False)
    assert acked.status_code == 303
    assert "论文录用通知" not in client.get("/mail?view=unread").text
    assert client.get("/api/v1/mail?view=all").json()


def test_relabel_writes_a_reviewable_rule(web):
    client, settings = web
    login(client)
    response = client.post(
        "/mail/2/label",
        data={"csrf": csrf_of(client), "category": "paper_advisor", "tags": "paper, deadline"},
        follow_redirects=False,
    )
    assert response.status_code == 303

    rules = settings.mail_rules_file.read_text(encoding="utf-8")
    assert "learned-" in rules
    assert "club@example.com" in rules
    assert "category: paper_advisor" in rules
    detail = client.get("/mail/2")
    assert "论文/导师" in detail.text


def test_search_returns_line_citations(web):
    client, settings = web
    login(client)
    page = client.get("/search", params={"q": "报名截止"})
    assert page.status_code == 200
    assert "course.md" in page.text
    assert "报名" in page.text
    assert re.search(r"course\.md:\d", page.text), "检索结果必须带行号"

    blocked = client.get("/doc", params={"path": "/etc/passwd"})
    assert blocked.status_code == 403


def test_doc_view_shows_original_lines(web):
    client, settings = web
    login(client)
    note = settings.vault_dir / "notes" / "course.md"
    page = client.get("/doc", params={"path": str(note), "start": 3, "end": 3})
    assert page.status_code == 200
    assert "报名截止时间" in page.text


def test_mobile_draft_edit_and_confirm_with_revision(web):
    client, settings = web
    login(client)
    csrf = csrf_of(client)

    created = client.post("/mail/1/briefing", data={"csrf": csrf}, follow_redirects=False)
    assert created.status_code == 303
    location = created.headers["location"]
    assert location.startswith("/drafts/")

    page = client.get(location)
    assert page.status_code == 200
    assert "确认并归档" in page.text
    old_revision = re.search(r'name="revision" value="([0-9a-f]+)"', page.text).group(1)

    saved = client.post(
        f"{location}/save",
        data={"csrf": csrf, "body": "我的决定：参加，周五前报名。\n"},
        follow_redirects=False,
    )
    assert saved.status_code == 303

    stale = client.post(
        f"{location}/confirm",
        data={"csrf": csrf, "revision": old_revision},
        follow_redirects=False,
    )
    assert stale.status_code == 409
    assert "内容已更新" in stale.text
    assert not list((settings.vault_dir / "outbox").glob("*.md"))

    page = client.get(location)
    new_revision = re.search(r'name="revision" value="([0-9a-f]+)"', page.text).group(1)
    assert new_revision != old_revision
    confirmed = client.post(
        f"{location}/confirm",
        data={"csrf": csrf, "revision": new_revision},
        follow_redirects=False,
    )
    assert confirmed.status_code == 303
    assert "confirmed=1" in confirmed.headers["location"]

    files = list((settings.vault_dir / "outbox").glob("*.md"))
    assert len(files) == 1
    assert "我的决定：参加" in files[0].read_text(encoding="utf-8")

    done = client.get(location)
    assert "已确认" in done.text
    assert "我知道了，停止提醒" not in client.get("/").text


def test_confirm_requires_csrf(web):
    client, _ = web
    login(client)
    created = client.post(
        "/mail/1/briefing", data={"csrf": csrf_of(client)}, follow_redirects=False
    )
    location = created.headers["location"]
    response = client.post(
        f"{location}/confirm", data={"revision": "deadbeef"}, follow_redirects=False
    )
    assert response.status_code == 400


def test_manifest_for_mobile(web):
    client, _ = web
    payload = client.get("/manifest.webmanifest").json()
    assert payload["start_url"] == "/"
    assert payload["display"] == "standalone"


def test_dashboard_and_traffic_endpoints(web, monkeypatch):
    import sqlite3
    from zoneinfo import ZoneInfo

    client, settings = web
    today_iso = datetime.now(ZoneInfo(settings.timezone)).date().isoformat()
    settings.traffic_db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.traffic_db_path)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS traffic_daily ("
        "day TEXT NOT NULL, is_proxied INTEGER NOT NULL, process TEXT NOT NULL, "
        "host TEXT NOT NULL, proxy_node TEXT NOT NULL, rule_group TEXT NOT NULL, "
        "upload_bytes INTEGER NOT NULL DEFAULT 0, download_bytes INTEGER NOT NULL DEFAULT 0, "
        "PRIMARY KEY (day, is_proxied, process, host, proxy_node, rule_group))"
    )
    conn.execute(
        "INSERT OR REPLACE INTO traffic_daily VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (today_iso, 1, "agy", "aicode.googleapis.com", "🇺🇸 美国 03", "AI", 1024, 2048),
    )
    conn.commit()
    conn.close()

    login(client)
    home = client.get("/")
    assert home.status_code == 200
    assert "今日流量" in home.text
    assert "3.00 KB" in home.text

    summary = client.get("/api/traffic/summary")
    assert summary.status_code == 200
    payload = summary.json()
    assert payload["ok"] is True
    assert payload["total_bytes"] == 3072
    assert "aicode.googleapis.com" not in payload["html"]  # 卡片只列 Top 进程
    assert "agy" in payload["html"]

    detail_html = client.get("/api/traffic/detail")
    assert detail_html.status_code == 200
    assert "Top 10 进程" in detail_html.text
    assert "aicode.googleapis.com" in detail_html.text
    assert "最近 7 天趋势" in detail_html.text

    detail_json = client.get("/api/traffic/detail", params={"format": "json"}).json()
    assert detail_json["ok"] is True
    assert detail_json["total_bytes"] == 3072

    bad_refresh = client.post("/api/traffic/refresh", data={}, follow_redirects=False)
    assert bad_refresh.status_code == 400

    monkeypatch.setattr("your_assistant.web.sync_all_remote_traffic", lambda _s: [])
    ok_refresh = client.post(
        "/api/traffic/refresh", data={"csrf": csrf_of(client)}, follow_redirects=False
    )
    assert ok_refresh.status_code == 200
    assert ok_refresh.json()["ok"] is True


def test_calendar_card_displays_events_and_adds_timed_and_all_day(web):
    client, settings = web
    cal_store: _MemoryCalendarStore = client.calendar_store  # type: ignore[attr-defined]
    tz = ZoneInfo(settings.timezone)
    today = datetime.now(tz).date()
    cal_store.events.extend(
        [
            CalendarEvent(
                id="native-1",
                calendar="工作",
                title="导师讨论",
                start=datetime(today.year, today.month, today.day, 14, 0, tzinfo=tz),
                end=datetime(today.year, today.month, today.day, 15, 0, tzinfo=tz),
                all_day=False,
                location="204",
            ),
            CalendarEvent(
                id="native-2",
                calendar="个人",
                title="体检预约日",
                start=datetime(today.year, today.month, today.day, 0, 0, tzinfo=tz),
                end=datetime(today.year, today.month, today.day, 0, 0, tzinfo=tz),
                all_day=True,
            ),
        ]
    )

    login(client)
    home = client.get("/")
    assert home.status_code == 200
    assert "今日日程" in home.text
    assert "体检预约日" in home.text
    assert "导师讨论" in home.text
    assert "14:00–15:00" in home.text
    assert "cal-week" in home.text
    assert "calendar-month-pop" in home.text
    assert "/calendar/parse" in home.text
    assert 'name="action"' not in home.text  # 防止 DOM 遮蔽 form.action
    # 全天事件排在时段事件前
    assert home.text.index("体检预约日") < home.text.index("导师讨论")

    csrf = csrf_of(client)
    headers = {"X-Requested-With": "fetch"}

    # 缺少 CSRF 拒绝
    no_csrf = client.post("/calendar/add", data={"text": "16:00 组会"}, headers=headers)
    assert no_csrf.status_code == 400
    assert client.post("/calendar/parse", data={"text": "明天下午3点开会"}).status_code == 400
    # 空输入拒绝
    empty_res = client.post("/calendar/add", data={"csrf": csrf, "text": "   "}, headers=headers)
    assert empty_res.status_code == 400
    assert client.post("/calendar/parse", data={"csrf": csrf, "text": "  "}).status_code == 400

    # 1) 自然语言解析预览（跨天 + 时段 + 地点），不立即写入
    tomorrow = today + timedelta(days=1)
    parsed_res = client.post(
        "/calendar/parse",
        data={"csrf": csrf, "text": "明天下午3点半开组会1小时 @204"},
        headers=headers,
    )
    assert parsed_res.status_code == 200
    parsed = parsed_res.json()["parsed"]
    assert parsed["date"] == tomorrow.isoformat()
    assert parsed["start_time"] == "15:30"
    assert parsed["end_time"] == "16:30"
    assert parsed["location"] == "204"
    assert parsed["all_day"] is False
    assert cal_store.calls == []  # 预览阶段绝不写入日历

    # 2) 预览确认后写入（并自动切换到对应日期展示）
    confirmed_res = client.post(
        "/calendar/add",
        data={
            "csrf": csrf,
            "date": parsed["date"],
            "title": parsed["title"],
            "all_day": "false",
            "start_time": parsed["start_time"],
            "end_time": parsed["end_time"],
            "location": parsed["location"],
        },
        headers=headers,
    )
    assert confirmed_res.status_code == 200
    p_conf = confirmed_res.json()
    assert p_conf["ok"] is True
    assert p_conf["selected_iso"] == tomorrow.isoformat()
    assert "15:30–16:30" in p_conf["html"]
    assert "204" in p_conf["html"]

    # 3) 兼容直接提交自然语言/旧格式（未说结束时间 -> 纯时间点）
    res1 = client.post("/calendar/add", data={"csrf": csrf, "text": "16:00 组会"}, headers=headers)
    assert res1.status_code == 200
    assert "16:00" in res1.json()["html"]
    assert "16:00–16:30" not in res1.json()["html"]
    assert "已加入" in res1.json()["html"]

    res2 = client.post(
        "/calendar/add", data={"csrf": csrf, "text": "17:00-18:30 评审"}, headers=headers
    )
    assert res2.status_code == 200
    assert "17:00–18:30" in res2.json()["html"]

    res3 = client.post("/calendar/add", data={"csrf": csrf, "text": "取快递"}, headers=headers)
    assert res3.status_code == 200
    assert "取快递" in res3.json()["html"]

    assert len(cal_store.calls) == 4
    assert cal_store.calls[0]["day"] == tomorrow.isoformat()
    assert cal_store.calls[0]["start_time"] == "15:30"
    assert cal_store.calls[0]["end_time"] == "16:30"
    assert cal_store.calls[0]["location"] == "204"
    assert cal_store.calls[1]["start_time"] == "16:00"
    assert cal_store.calls[1]["end_time"] == ""
    assert cal_store.calls[2]["start_time"] == "17:00"
    assert cal_store.calls[2]["end_time"] == "18:30"
    assert cal_store.calls[3]["all_day"] is True
    assert cal_store.calls[3]["title"] == "取快递"

    # 4) 自然语言修改：解析预览（不修改）-> /calendar/apply 确认修改
    upd_parse = client.post(
        "/calendar/parse",
        data={
            "csrf": csrf,
            "selected_date": today.isoformat(),
            "text": "把导师讨论改到明天下午4点",
        },
        headers=headers,
    )
    assert upd_parse.status_code == 200
    upd_info = upd_parse.json()["parsed"]
    assert upd_info["action"] == "update"
    assert upd_info["event_id"] == "native-1"
    assert upd_info["date"] == tomorrow.isoformat()
    assert upd_info["start_time"] == "16:00"
    assert upd_info["end_time"] == ""

    # 无 CSRF 拒绝 apply
    no_csrf_apply = client.post(
        "/calendar/apply", data={"action": "delete", "event_id": "native-1"}
    )
    assert no_csrf_apply.status_code == 400

    upd_apply = client.post(
        "/calendar/apply",
        data={
            "csrf": csrf,
            "op": "update",
            "event_id": upd_info["event_id"],
            "target_date": upd_info["target_date"],
            "target_title": upd_info["target_title"],
            "date": upd_info["date"],
            "title": upd_info["title"],
            "all_day": "false",
            "start_time": upd_info["start_time"],
            "end_time": upd_info["end_time"],
            "location": upd_info["location"],
        },
        headers=headers,
    )
    assert upd_apply.status_code == 200
    assert "已修改为" in upd_apply.json()["html"]
    assert "导师讨论" in upd_apply.json()["html"]

    # 5) 自然语言删除：解析预览（不删除）-> /calendar/apply 确认删除
    del_parse = client.post(
        "/calendar/parse",
        data={"csrf": csrf, "selected_date": today.isoformat(), "text": "取消体检预约日"},
        headers=headers,
    )
    assert del_parse.status_code == 200
    del_info = del_parse.json()["parsed"]
    assert del_info["action"] == "delete"
    assert del_info["event_id"] == "native-2"
    assert any(ev.id == "native-2" for ev in cal_store.events)

    del_apply = client.post(
        "/calendar/apply",
        data={
            "csrf": csrf,
            "action": "delete",
            "event_id": del_info["event_id"],
            "target_date": del_info["target_date"],
            "target_title": del_info["target_title"],
            "target_time_label": del_info["target_time_label"],
            "target_calendar": del_info["target_calendar"],
            "date": del_info["date"],
            "title": del_info["title"],
        },
        headers=headers,
    )
    assert del_apply.status_code == 200
    assert "已删除" in del_apply.json()["html"]
    assert all(ev.id != "native-2" for ev in cal_store.events)

    # 切换日期接口：今天剩 3 条（组会/评审/取快递），明天有 2 条（开组会/导师讨论）
    api_today = client.get("/api/calendar/today")
    assert api_today.status_code == 200
    assert len(api_today.json()["events"]) == 3

    api_tomorrow = client.get("/api/calendar/today", params={"date": tomorrow.isoformat()})
    assert api_tomorrow.status_code == 200
    assert api_tomorrow.json()["selected_iso"] == tomorrow.isoformat()
    assert len(api_tomorrow.json()["timed_events"]) == 2
    assert "回今天" in api_tomorrow.json()["html"]


def test_calendar_error_degrades_gracefully(settings, monkeypatch):
    monkeypatch.setenv("ASSISTANT_PASSWORD", "test-pass")
    settings = load_settings(env_file=Path("/nonexistent/.env"))
    conn = connect(settings.db_path)
    migrate(conn)
    conn.close()

    client = TestClient(create_app(settings, calendar_store=_FailingCalendarStore()))
    login(client)

    home = client.get("/")
    assert home.status_code == 200
    assert "未获得 macOS 日历访问权限" in home.text

    csrf = csrf_of(client)
    res = client.post(
        "/calendar/add",
        data={"csrf": csrf, "text": "14:00 组会"},
        headers={"X-Requested-With": "fetch"},
    )
    assert res.status_code == 502
    assert res.json()["ok"] is False
    assert "权限" in res.json()["error"]
