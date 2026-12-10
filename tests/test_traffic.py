from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from your_assistant.config import load_settings
from your_assistant.traffic import (
    fmt_bytes,
    load_remote_cached_rows,
    load_traffic_report,
    read_local_traffic_rows,
    render_traffic_markdown,
    sync_remote_traffic,
)


def seed_traffic_db(
    db_path: Path, rows: list[tuple[str, int, str, str, str, str, int, int]]
) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS traffic_daily (
            day TEXT NOT NULL,
            is_proxied INTEGER NOT NULL,
            process TEXT NOT NULL,
            host TEXT NOT NULL,
            proxy_node TEXT NOT NULL,
            rule_group TEXT NOT NULL,
            upload_bytes INTEGER NOT NULL DEFAULT 0,
            download_bytes INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (day, is_proxied, process, host, proxy_node, rule_group)
        );
        """
    )
    conn.executemany(
        """
        INSERT OR REPLACE INTO traffic_daily (
            day, is_proxied, process, host, proxy_node, rule_group, upload_bytes, download_bytes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.commit()
    conn.close()


def test_fmt_bytes():
    assert fmt_bytes(0) == "0 B"
    assert fmt_bytes(512) == "512 B"
    assert fmt_bytes(1024) == "1.00 KB"
    assert fmt_bytes(1024 * 1024 * 2) == "2.00 MB"
    assert fmt_bytes(1024**3 * 3) == "3.00 GB"


def test_local_traffic_excludes_direct_from_proxied_total(settings):
    today = date(2026, 11, 24)
    seed_traffic_db(
        settings.traffic_db_path,
        [
            (today.isoformat(), 1, "agy", "aicode.googleapis.com", "🇺🇸 美国 03", "AI", 1000, 2000),
            (today.isoformat(), 0, "RustDesk", "192.0.2.10", "DIRECT", "DIRECT", 5000, 9000),
        ],
    )
    rows, ok, err = read_local_traffic_rows(settings.traffic_db_path, today, today)
    assert ok and err == ""
    assert len(rows) == 2

    report = load_traffic_report(settings, today)
    assert report.upload == 1000
    assert report.download == 2000
    assert report.total == 3000
    assert report.direct_total == 14000
    assert len(report.machines) == 1
    assert report.machines[0].label == "本机"
    assert report.machines[0].total == 3000
    assert report.top_processes[0].name == "agy"


def test_sync_remote_traffic_writes_cache_and_preserves_on_failure(tmp_path):
    dest = tmp_path / "remote" / "gpu-server"
    today = date.today().isoformat()
    payload = {
        "rows": [
            [today, 1, "curl", "releases.openai.com", "🇺🇸 美国 03", "Proxy", 1024, 1024 * 1024],
        ]
    }

    class OkResult:
        returncode = 0
        stdout = json.dumps(payload).encode("utf-8")
        stderr = b""

    ok, err = sync_remote_traffic("gpu-server", dest, runner=lambda *a, **k: OkResult())
    assert ok and err == ""
    rows, avail, stale, synced_at, status_err = load_remote_cached_rows(
        "gpu-server", dest, date.today(), date.today()
    )
    assert avail and not stale and synced_at and status_err == ""
    assert len(rows) == 1 and rows[0].process == "curl"

    class FailResult:
        returncode = 255
        stdout = b""
        stderr = b"ssh: connect to host gpu-server: Connection timed out"

    ok2, err2 = sync_remote_traffic("gpu-server", dest, runner=lambda *a, **k: FailResult())
    assert not ok2 and "gpu-server" in err2

    rows2, avail2, stale2, synced_at2, status_err2 = load_remote_cached_rows(
        "gpu-server", dest, date.today(), date.today()
    )
    assert avail2 and stale2
    assert synced_at2 == synced_at
    assert "Connection timed out" in status_err2
    assert len(rows2) == 1


def test_combined_aggregation_and_7d_trend(settings, monkeypatch):
    today = date(2026, 11, 24)
    yesterday = today - timedelta(days=1)
    monkeypatch.setenv("ASSISTANT_REMOTE_TRAFFIC_HOSTS", "gpu-server")
    settings = load_settings(env_file=Path("/nonexistent/.env"))

    seed_traffic_db(
        settings.traffic_db_path,
        [
            (today.isoformat(), 1, "agy", "aicode.googleapis.com", "🇺🇸 美国 03", "AI", 1000, 3000),
            (yesterday.isoformat(), 1, "codex", "ab.chatgpt.com", "🇺🇸 美国 03", "AI", 500, 1500),
        ],
    )

    remote_payload = {
        "rows": [
            [today.isoformat(), 1, "agy", "aicode.googleapis.com", "🇺🇸 美国 03", "AI", 2000, 4000],
            [today.isoformat(), 1, "curl", "releases.openai.com", "🇯🇵 日本 01", "Proxy", 500, 9500],
            [
                yesterday.isoformat(),
                1,
                "agy",
                "play.googleapis.com",
                "🇺🇸 美国 03",
                "AI",
                1000,
                1000,
            ],
        ]
    }

    class OkResult:
        returncode = 0
        stdout = json.dumps(remote_payload).encode("utf-8")
        stderr = b""

    report = load_traffic_report(
        settings,
        today,
        refresh_remote=True,
        runner=lambda *a, **k: OkResult(),
    )
    assert report.total == 20000
    assert report.upload == 3500
    assert report.download == 16500
    assert [m.label for m in report.machines] == ["本机", "gpu-server"]
    assert report.machines[0].total == 4000
    assert report.machines[0].pct == 20.0
    assert report.machines[1].total == 16000
    assert report.machines[1].pct == 80.0

    # 同一进程 agy 跨两台机器应累加：4000 + 6000 = 10000，占比 50.0%
    proc_map = {item.name: item for item in report.top_processes}
    assert proc_map["agy"].total == 10000
    assert proc_map["agy"].pct == 50.0
    assert proc_map["curl"].total == 10000

    # 同一域名 aicode.googleapis.com 跨两台机器应累加：4000 + 6000 = 10000
    host_map = {item.name: item for item in report.top_hosts}
    assert host_map["aicode.googleapis.com"].total == 10000

    assert len(report.trend_7d) == 7
    assert report.trend_7d[-1].day == today.isoformat()
    assert report.trend_7d[-1].total == 20000
    assert report.trend_7d[-1].by_machine == {"local": 4000, "gpu-server": 16000}
    assert report.trend_7d[-2].day == yesterday.isoformat()
    assert report.trend_7d[-2].total == 4000

    md = "\n".join(render_traffic_markdown(report))
    assert "## 代理流量" in md
    assert "本机" in md and "gpu-server" in md
    assert "aicode.googleapis.com" in md
