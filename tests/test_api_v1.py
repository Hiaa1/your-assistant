from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from your_assistant.config import load_settings
from your_assistant.db import connect, migrate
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


class _FakeCalendarStore:
    def __init__(self, tz_name: str = "Asia/Shanghai") -> None:
        self.tz = ZoneInfo(tz_name)
        self.events: list[CalendarEvent] = []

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

    def update_event(self, **kwargs) -> CalendarEvent:  # pragma: no cover
        raise NotImplementedError

    def delete_event(self, **kwargs) -> bool:  # pragma: no cover
        return True


def _make_client(
    tmp_path: Path,
    monkeypatch,
    *,
    calendar_store: _FakeCalendarStore | None = None,
):
    vault = tmp_path / "vault"
    data = tmp_path / "data"
    rules = tmp_path / "rules"
    memory = tmp_path / "memory"
    for folder in (vault, data, rules, memory):
        folder.mkdir(parents=True, exist_ok=True)
    env = {
        "ASSISTANT_VAULT_DIR": str(vault),
        "ASSISTANT_DATA_DIR": str(data),
        "ASSISTANT_RULES_FILE": str(rules / "lessons.md"),
        "ASSISTANT_MAIL_RULES_FILE": str(rules / "mail_rules.yaml"),
        "ASSISTANT_MEMORY_DIR": str(memory),
        "ASSISTANT_INDEX_DIRS": str(vault),
        "ASSISTANT_PASSWORD": "secret-password",
        "ASSISTANT_ACCESS_KEY": "test-bearer-key",
        "ASSISTANT_SESSION_SECRET": "test-session-secret",
        "ASSISTANT_CALENDAR_ENABLED": "1",
        "ASSISTANT_CALENDAR_NAME": "Personal",
        "ASSISTANT_EINK_ENABLED": "0",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    settings = load_settings(tmp_path / ".env.none")
    app = create_app(settings, start_jobs=False, calendar_store=calendar_store)
    return TestClient(app), settings


AUTH = {"Authorization": "Bearer test-bearer-key"}


def test_health_no_auth_and_auth_guard(tmp_path: Path, monkeypatch) -> None:
    client, _ = _make_client(tmp_path, monkeypatch)
    health = client.get("/api/v1/health")
    assert health.status_code == 200
    payload = health.json()
    assert payload["ok"] is True
    assert payload["app"] == "your-assistant"

    unauth = client.get("/api/v1/bootstrap?weather=0")
    assert unauth.status_code == 401
    bad = client.get("/api/v1/bootstrap?weather=0", headers={"Authorization": "Bearer wrong"})
    assert bad.status_code == 401

    ok = client.get("/api/v1/bootstrap?weather=0", headers=AUTH)
    assert ok.status_code == 200
    assert ok.json()["ok"] is True


def test_tasks_lifecycle_and_web_interop(tmp_path: Path, monkeypatch) -> None:
    client, _ = _make_client(tmp_path, monkeypatch)

    added = client.post(
        "/api/v1/tasks/add",
        headers=AUTH,
        json={"title": "写 macOS App 架构", "minutes": 30, "start": True},
    )
    assert added.status_code == 200
    data = added.json()
    assert data["count"] == 1
    assert data["tasks"][0]["title"] == "写 macOS App 架构"
    assert data["tasks"][0]["minutes"] == 30
    assert data["tasks"][0]["running"] is True
    assert data["running"]["title"] == "写 macOS App 架构"

    # Web 首页应能看到同一条任务
    login = client.get("/login?key=test-bearer-key", follow_redirects=False)
    assert login.status_code == 303
    home = client.get("/")
    assert home.status_code == 200
    assert "写 macOS App 架构" in home.text

    # stop -> toggle -> reset -> delete
    stopped = client.post("/api/v1/tasks/0/stop", headers=AUTH)
    assert stopped.json()["tasks"][0]["running"] is False

    toggled = client.post("/api/v1/tasks/0/toggle", headers=AUTH)
    assert toggled.json()["tasks"][0]["done"] is True

    reset = client.post("/api/v1/tasks/0/reset", headers=AUTH)
    assert reset.json()["tasks"][0]["spent"] == 0

    deleted = client.delete("/api/v1/tasks/0", headers=AUTH)
    assert deleted.json()["count"] == 0


def test_calendar_api_endpoints(tmp_path: Path, monkeypatch) -> None:
    store = _FakeCalendarStore()
    client, _ = _make_client(tmp_path, monkeypatch, calendar_store=store)

    res = client.post(
        "/api/v1/calendar/apply",
        headers=AUTH,
        json={
            "action": "add",
            "date": "2026-12-06",
            "title": "组会讨论",
            "start_time": "15:00",
            "end_time": "16:00",
            "all_day": False,
            "location": "会议室 B",
        },
    )
    assert res.status_code == 200
    assert res.json()["ok"] is True
    assert len(store.events) == 1

    cal = client.get("/api/v1/calendar?date=2026-12-06", headers=AUTH)
    assert cal.status_code == 200
    body = cal.json()
    assert body["selected_iso"] == "2026-12-06"
    assert len(body["week_days"]) == 7
    assert body["week_days"][3]["iso"] == "2026-12-06"
    assert body["week_days"][3]["is_selected"] is True
    assert any(ev["title"] == "组会讨论" for ev in body["timed_events"])


def test_mail_list_detail_and_relabel(tmp_path: Path, monkeypatch) -> None:
    client, settings = _make_client(tmp_path, monkeypatch)
    conn = connect(settings.db_path)
    migrate(conn)
    repo = MailRepository(conn)
    repo.insert(
        MailMessage(
            message_id="<m1@example.edu>",
            thread_key="thread-1",
            subject="论文修改意见",
            sender="advisor@example.edu",
            recipients=("me@example.edu",),
            sent_at=datetime(2026, 12, 6, 9, 30, tzinfo=UTC),
            body_text="请看附件中的修改批注。",
            body_html="<p>请看附件中的<strong>修改批注</strong>。</p>",
            server_unseen=True,
            importance=Importance.CRITICAL,
            category=Category.PAPER_ADVISOR,
            notify=Notify.IMMEDIATE,
        ),
        is_new=True,
        classification=Classification(
            importance=Importance.CRITICAL,
            category=Category.PAPER_ADVISOR,
            notify=Notify.IMMEDIATE,
            reason="导师邮件",
        ),
    )
    msg_id = repo.list_unread(limit=1)[0].id
    assert msg_id is not None
    conn.close()

    listed = client.get("/api/v1/mails?view=unread", headers=AUTH)
    assert listed.status_code == 200
    assert len(listed.json()["messages"]) == 1
    assert listed.json()["messages"][0]["category_label"] == "论文/导师"

    detail = client.get(f"/api/v1/mails/{msg_id}", headers=AUTH)
    assert detail.status_code == 200
    detail_msg = detail.json()["message"]
    assert "<strong>修改批注</strong>" in detail_msg["body_html"]
    assert detail_msg["unread"] is False  # 查看详情后自动标已读

    relabel = client.post(
        f"/api/v1/mails/{msg_id}/label",
        headers=AUTH,
        json={"category": "event", "tags": ["学术"]},
    )
    assert relabel.status_code == 200
    assert relabel.json()["message"]["category"] == "event"


def test_reviews_search_and_doc_security(tmp_path: Path, monkeypatch) -> None:
    client, settings = _make_client(tmp_path, monkeypatch)
    reviews_dir = settings.vault_dir / "reviews"
    reviews_dir.mkdir(parents=True, exist_ok=True)
    (reviews_dir / "2026-12-06.md").write_text(
        "# 2026-12-06 复盘\n\n## 今日高亮\n- 完成了 macOS App 后端 API\n",
        encoding="utf-8",
    )
    note = settings.vault_dir / "architecture.md"
    note.write_text("# 架构说明\n\nSwiftUI 菜单栏常驻应用与 FastAPI 共享后端。\n", encoding="utf-8")

    rev_list = client.get("/api/v1/reviews", headers=AUTH)
    assert rev_list.status_code == 200
    assert rev_list.json()["reviews"][0]["day"] == "2026-12-06"

    rev_detail = client.get("/api/v1/reviews/2026-12-06", headers=AUTH)
    assert rev_detail.status_code == 200
    assert rev_detail.json()["exists"] is True
    assert "macOS App 后端 API" in rev_detail.json()["markdown"]

    search = client.get("/api/v1/search?q=SwiftUI", headers=AUTH)
    assert search.status_code == 200
    hits = search.json()["hits"]
    assert hits
    assert hits[0]["path"] == str(note)

    doc = client.get("/api/v1/doc", headers=AUTH, params={"path": str(note), "start": 1, "end": 5})
    assert doc.status_code == 200
    assert any("SwiftUI" in row["text"] for row in doc.json()["excerpt"])

    forbidden = client.get("/api/v1/doc", headers=AUTH, params={"path": "/etc/hosts"})
    assert forbidden.status_code == 403


def test_eink_status_and_preview(tmp_path: Path, monkeypatch) -> None:
    client, settings = _make_client(tmp_path, monkeypatch)

    empty = client.get("/api/v1/eink/status", headers=AUTH)
    assert empty.status_code == 200
    assert empty.json()["has_preview"] is False
    assert client.get("/api/v1/eink/preview.png", headers=AUTH).status_code == 404

    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
    (settings.data_dir / "eink_latest.png").write_bytes(png_bytes)

    ready = client.get("/api/v1/eink/status", headers=AUTH)
    assert ready.status_code == 200
    assert ready.json()["has_preview"] is True
    assert ready.json()["mtime"] > 0

    img = client.get("/api/v1/eink/preview.png", headers=AUTH)
    assert img.status_code == 200
    assert img.headers["content-type"] == "image/png"
    assert img.content == png_bytes


def test_traffic_and_blog_endpoints(tmp_path: Path, monkeypatch) -> None:
    client, settings = _make_client(tmp_path, monkeypatch)

    # 流量接口在无本地 Clash DB 时也应安全返回空报表而非 500
    monkeypatch.setenv("ASSISTANT_TRAFFIC_DB", str(tmp_path / "missing_traffic.db"))
    monkeypatch.setenv("ASSISTANT_REMOTE_TRAFFIC_HOSTS", "")
    traffic = client.get("/api/v1/traffic?date=2026-12-06", headers=AUTH)
    assert traffic.status_code == 200
    t_body = traffic.json()
    assert t_body["ok"] is True
    assert t_body["day"] == "2026-12-06"
    assert len(t_body["trend_7d"]) == 7

    # 博客列表与文章详情
    blog_dir = settings.vault_dir / "blog"
    blog_dir.mkdir(parents=True, exist_ok=True)
    (blog_dir / "first-post.md").write_text(
        "# 第一篇像素博客\n\n> 写在本地的思考记录\n\n正文包含 `SwiftUI` 与本地优先。\n",
        encoding="utf-8",
    )
    listed = client.get("/api/v1/blog", headers=AUTH)
    assert listed.status_code == 200
    posts = listed.json()["posts"]
    assert len(posts) == 1
    assert posts[0]["slug"] == "first-post"
    assert posts[0]["title"] == "第一篇像素博客"

    detail = client.get("/api/v1/blog/first-post", headers=AUTH)
    assert detail.status_code == 200
    assert "<code>SwiftUI</code>" in detail.json()["post"]["html"]

    missing = client.get("/api/v1/blog/no-such-post", headers=AUTH)
    assert missing.status_code == 404
