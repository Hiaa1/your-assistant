from __future__ import annotations

import json
import sqlite3
import tarfile
from datetime import UTC, date, datetime, time, timedelta
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from your_assistant.agentlog import (
    clip_to_window,
    collect_local,
    corrections,
    fetch_remote_sessions,
    parse_agy_session,
    parse_codex_session,
    parse_pi_session,
)
from your_assistant.review import run_digest, write_digest

TZ = ZoneInfo("Asia/Shanghai")


def _iso(day: date, hour: int = 10) -> str:
    return datetime.combine(day, time(hour, 0), tzinfo=TZ).isoformat()


def write_pi(path: Path, day: date, *, cwd: str = "/home/hia/proj/demo") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    events = [
        {"type": "session", "id": "pi-1", "timestamp": _iso(day), "cwd": cwd},
        {
            "type": "message",
            "timestamp": _iso(day, 10),
            "message": {"role": "user", "content": [{"type": "text", "text": "帮我更新索引"}]},
        },
        {
            "type": "message",
            "timestamp": _iso(day, 11),
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "我把报名截止时间当成了活动开始时间。"},
                    {"type": "toolCall", "name": "edit"},
                ],
            },
        },
        {
            "type": "message",
            "timestamp": _iso(day, 12),
            "message": {
                "role": "user",
                "content": [{"type": "text", "text": "不对，不要把这个当成活动开始时间，分开标注"}],
            },
        },
    ]
    path.write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in events), encoding="utf-8"
    )


def write_codex(path: Path, day: date, *, cwd: str = "/home/dev/demo_project") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    events = [
        {
            "timestamp": _iso(day),
            "type": "session_meta",
            "payload": {"session_id": "codex-1", "cwd": cwd, "timestamp": _iso(day)},
        },
        {
            "timestamp": _iso(day, 10),
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": "在 remote-host 上跑一遍实验"}],
            },
        },
        {
            "timestamp": _iso(day, 11),
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "assistant",
                "content": [
                    {"type": "output_text", "text": "已在 remote-host 上启动，日志在 /tmp/run.log"}
                ],
            },
        },
        {
            "timestamp": _iso(day, 12),
            "type": "response_item",
            "payload": {"type": "custom_tool_call", "name": "exec"},
        },
    ]
    path.write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in events), encoding="utf-8"
    )


def _at(day: date, minutes: int) -> str:
    return (datetime.combine(day, time.min, tzinfo=TZ) + timedelta(minutes=minutes)).isoformat()


def write_pi_multi_day(path: Path, old: date, today: date, *, include_today: bool = True) -> None:
    """一个几天前创建、今天又继续聊的 pi 会话。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    events = [
        {
            "type": "session",
            "id": "pi-span",
            "timestamp": _at(old, 780),
            "cwd": "/home/hia/proj/legacy",
        },
        {
            "type": "message",
            "timestamp": _at(old, 800),
            "message": {
                "role": "user",
                "content": [{"type": "text", "text": "旧话题：重写索引脚本"}],
            },
        },
        {
            "type": "message",
            "timestamp": _at(old, 900),
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "旧回复：索引脚本已重写"},
                    {"type": "toolCall", "name": "rewrite"},
                ],
            },
        },
        {
            "type": "message",
            "timestamp": _at(today, 540),
            "message": {
                "role": "user",
                "content": [{"type": "text", "text": "新话题：索引加增量更新"}],
            },
        },
        {
            "type": "message",
            "timestamp": _at(today, 600),
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "新回复：增量更新已提交"},
                    {"type": "toolCall", "name": "edit"},
                ],
            },
        },
    ]
    if not include_today:
        events = events[:3]
    path.write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in events), encoding="utf-8"
    )


@pytest.fixture
def logs(settings):
    today = datetime.now(TZ).date()
    write_pi(settings.agent_log_root / "proj-demo" / "s1.jsonl", today)
    write_codex(settings.codex_log_root / "2026" / "11" / "17" / "c1.jsonl", today)
    return today


def test_parse_pi_and_codex_sessions(logs, settings):
    pi_file = next(settings.agent_log_root.rglob("*.jsonl"))
    codex_file = next(settings.codex_log_root.rglob("*.jsonl"))
    pi = parse_pi_session(pi_file)
    codex = parse_codex_session(codex_file)
    assert pi and pi.project == "demo" and pi.tools["edit"] == 1
    assert codex and codex.project == "demo_project" and codex.tools["exec"] == 1
    assert len(pi.user_turns) == 2


def test_collect_filters_by_day(logs, settings):
    day = logs
    sessions = collect_local(settings.agent_log_root, settings.codex_log_root, day, TZ)
    assert {session.source for session in sessions} == {"pi", "codex"}
    tomorrow = day + timedelta(days=1)
    assert collect_local(settings.agent_log_root, settings.codex_log_root, tomorrow, TZ) == []


def test_digest_detects_corrections_and_writes_files(logs, settings):
    digest = run_digest(settings, logs, use_llm=False)
    assert len(digest.sessions) == 2
    assert not digest.used_llm
    assert "demo_project" in digest.markdown
    assert "报名截止时间" in digest.markdown

    detected = corrections(digest.sessions)
    assert detected and "不要把这个当成活动开始时间" in detected[0]["user_said"]

    write_digest(settings, digest)
    assert digest.review_path and digest.review_path.exists()
    assert digest.cases_path and digest.cases_path.exists()
    assert "纠错案例" in digest.cases_path.read_text(encoding="utf-8")


def test_multi_day_session_only_keeps_today_turns(logs, settings):
    """几天前创建、今天继续聊的会话：只取今天，历史只记数量。"""
    today = logs
    old = today - timedelta(days=2)
    write_pi_multi_day(settings.agent_log_root / "legacy" / "span.jsonl", old, today)

    digest = run_digest(settings, today, use_llm=False)
    assert "新话题：索引加增量更新" in digest.markdown
    assert "旧话题" not in digest.markdown
    assert "旧回复" not in digest.markdown

    legacy = next(session for session in digest.sessions if session.project == "legacy")
    assert legacy.history_turns == 2
    assert legacy.origin_at is not None and legacy.origin_at.date() == old
    assert legacy.tools["edit"] == 1 and "rewrite" not in legacy.tools
    assert "忽略 2 轮历史" in digest.markdown


def test_clip_keeps_today_turns_beyond_turn_limit(settings):
    """历史轮次再多，也不能把今天的轮次挤出 60 轮上限。"""
    today = datetime.now(TZ).date()
    old = today - timedelta(days=3)
    path = settings.agent_log_root / "long" / "s.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    events: list[dict] = [
        {"type": "session", "id": "pi-long", "timestamp": _at(old, 600), "cwd": "/p/long"}
    ]
    events += [
        {
            "type": "message",
            "timestamp": _at(old, 601 + index),
            "message": {
                "role": "user",
                "content": [{"type": "text", "text": f"历史第 {index} 句"}],
            },
        }
        for index in range(80)
    ]
    events.append(
        {
            "type": "message",
            "timestamp": _at(today, 60),
            "message": {"role": "user", "content": [{"type": "text", "text": "今天唯一一句"}]},
        }
    )
    path.write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in events), encoding="utf-8"
    )

    start = datetime.combine(today, time.min, tzinfo=TZ)
    end = start + timedelta(days=1)
    clipped = clip_to_window(parse_pi_session(path), start, end)
    assert clipped is not None
    assert [turn.text for turn in clipped.turns] == ["今天唯一一句"]
    assert clipped.history_turns == 80


def test_collect_skips_sessions_without_today_turns(settings):
    """今天没有新消息的旧会话，不再被当成今天的会话。"""
    today = datetime.now(TZ).date()
    write_pi_multi_day(
        settings.agent_log_root / "legacy" / "span.jsonl",
        today - timedelta(days=5),
        today,
        include_today=False,
    )
    assert collect_local(settings.agent_log_root, settings.codex_log_root, today, TZ) == []


def test_llm_payload_is_normalized(logs, settings, monkeypatch):
    class FakeLlm:
        available = True

        def complete_json(self, task, prompt):
            assert "报名截止时间" in prompt
            return {
                "projects": [
                    {
                        "name": "your-assistant 助手",
                        "did": ["写索引"],
                        "decisions": ["用 FTS5"],
                        "artifacts": [],
                    }
                ],
                "corrections": [
                    {
                        "problem": "混淆截止与开始时间",
                        "correction": "分开标注并给出处",
                        "rule": "不要混用截止时间和开始时间",
                    }
                ],
                "highlights": ["完成 Web 界面"],
                "followups": ["验证手机访问"],
            }

    monkeypatch.setattr("your_assistant.review.build_llm", lambda _settings: FakeLlm())
    digest = run_digest(settings, logs)
    assert digest.used_llm
    assert "your-assistant 助手" in digest.markdown
    assert "不要混用截止时间和开始时间" in digest.markdown
    assert "验证手机访问" in digest.markdown


def test_llm_failure_falls_back(logs, settings, monkeypatch):
    class BrokenLlm:
        available = True

        def complete_json(self, task, prompt):
            return None

    monkeypatch.setattr("your_assistant.review.build_llm", lambda _settings: BrokenLlm())
    digest = run_digest(settings, logs)
    assert not digest.used_llm
    assert any("LLM" in warning for warning in digest.warnings)


def _remote_tar(day: date) -> bytes:
    buffer = BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        path = ".pi/agent/sessions/remote/s1.jsonl"
        tmp = Path("/tmp/your-assistant-remote-pi.jsonl")
        write_pi(tmp, day, cwd="/home/hia/remote-project")
        data = tmp.read_bytes()
        info = tarfile.TarInfo(path)
        info.size = len(data)
        archive.addfile(info, BytesIO(data))
    return buffer.getvalue()


def test_remote_sessions_are_parsed_from_ssh_tar(logs, settings, tmp_path):
    payload = _remote_tar(logs)

    class Result:
        returncode = 0
        stdout = payload
        stderr = b""

    sessions, error = fetch_remote_sessions(
        "remote-host", tmp_path / "remote", runner=lambda *a, **k: Result()
    )
    assert error == ""
    assert sessions and sessions[0].host == "remote-host"
    assert sessions[0].project == "remote-project"


def test_remote_failure_becomes_warning(logs, settings, monkeypatch, tmp_path):
    class Result:
        returncode = 255
        stdout = b""
        stderr = b"ssh: connect to host remote-host port 22: Connection timed out"

    monkeypatch.setenv("ASSISTANT_REMOTE_AGENT_HOSTS", "remote-host")
    from your_assistant.config import load_settings

    settings = load_settings(env_file=Path("/nonexistent/.env"))
    monkeypatch.setattr(
        "your_assistant.review.fetch_remote_sessions",
        lambda host, destination: ([], "remote-host: 连接超时"),
    )
    digest = run_digest(settings, logs, use_llm=False)
    assert any("remote-host" in warning for warning in digest.warnings)
    assert "remote-host" in digest.markdown


def write_agy(
    agy_root: Path,
    cid: str,
    day: date,
    *,
    cwd: str = "/Users/me/personal_agent",
    internal: bool = False,
    meta_source: str = "json",
    old_day: date | None = None,
) -> Path:
    logs_dir = agy_root / "brain" / cid / ".system_generated" / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    transcript = logs_dir / "transcript.jsonl"

    def _utc(d: date, hour: int, minute: int = 0) -> str:
        return (
            datetime.combine(d, time(hour, minute), tzinfo=TZ)
            .astimezone(UTC)
            .isoformat()
            .replace("+00:00", "Z")
        )

    events: list[dict] = []
    if old_day is not None:
        events += [
            {
                "step_index": 0,
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "created_at": _utc(old_day, 23, 5),
                "content": (
                    "<USER_REQUEST>\n昨天的旧问题\n</USER_REQUEST>\n"
                    "<ADDITIONAL_METADATA>\n"
                    "The current local time is: yesterday.\n"
                    "</ADDITIONAL_METADATA>"
                ),
            },
            {
                "step_index": 1,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "created_at": _utc(old_day, 23, 6),
                "thinking": "old private thought",
                "tool_calls": [{"name": "old_tool", "args": {}}],
                "content": "昨天的旧回复",
            },
        ]

    events += [
        {
            "step_index": 2,
            "source": "USER_EXPLICIT",
            "type": "USER_INPUT",
            "created_at": _utc(day, 10, 35),
            "content": (
                "<USER_REQUEST>\n把 agy 会话纳入今日总结\n</USER_REQUEST>\n"
                "<ADDITIONAL_METADATA>\nThe current local time is: today.\n</ADDITIONAL_METADATA>\n"
                "<USER_SETTINGS_CHANGE>\nModel changed.\n</USER_SETTINGS_CHANGE>"
            ),
        },
        {
            "step_index": 3,
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "created_at": _utc(day, 10, 36),
            "thinking": "should not leak into summary",
            "tool_calls": [{"name": "read_file", "args": {"Path": "review.py"}}],
        },
        {
            "step_index": 4,
            "source": "MODEL",
            "type": "GENERIC",
            "created_at": _utc(day, 10, 36),
            "content": "tool output noise",
        },
        {
            "step_index": 5,
            "source": "SYSTEM",
            "type": "SYSTEM_MESSAGE",
            "created_at": _utc(day, 10, 36),
            "content": "system reminder noise",
        },
        {
            "step_index": 6,
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "created_at": _utc(day, 10, 37),
            "thinking": "more private thinking",
            "tool_calls": [{"name": "edit_file", "args": {}}],
            "content": "我只改了 pi 的配置路径。",
        },
        {
            "step_index": 7,
            "source": "USER_EXPLICIT",
            "type": "USER_INPUT",
            "created_at": _utc(day, 10, 38),
            "content": (
                "<USER_REQUEST>\n不对，也要改成读取 agy 的 transcript.jsonl\n</USER_REQUEST>"
            ),
        },
    ]
    body = "\n".join(json.dumps(item, ensure_ascii=False) for item in events)
    transcript.write_text(body, encoding="utf-8")
    # 写入 transcript_full 和 chunks，确认不会被重复计入
    (logs_dir / "transcript_full.jsonl").write_text(body, encoding="utf-8")
    chunk_dir = logs_dir / "chunks" / "transcript"
    chunk_dir.mkdir(parents=True, exist_ok=True)
    (chunk_dir / "00000000.jsonl").write_text(body, encoding="utf-8")

    if meta_source == "json":
        cache_dir = agy_root / "cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        meta_file = cache_dir / "conversation_metadata.json"
        existing = (
            json.loads(meta_file.read_text(encoding="utf-8"))
            if meta_file.exists()
            else {"conversations": {}}
        )
        existing["conversations"][cid] = {
            "summary": {"ID": cid, "WorkspaceURIs": [f"file://{cwd}"], "Internal": internal},
            "is_internal": internal,
        }
        meta_file.write_text(json.dumps(existing, ensure_ascii=False), encoding="utf-8")
    elif meta_source == "db":
        db_path = agy_root / "conversation_summaries.db"
        conn = sqlite3.connect(db_path)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS conversation_summaries ("
            "conversation_id TEXT PRIMARY KEY, "
            "workspace_uris TEXT NOT NULL, "
            "parent_conversation_id TEXT NOT NULL DEFAULT '', "
            "nesting_depth INTEGER NOT NULL DEFAULT 0)"
        )
        conn.execute(
            "INSERT OR REPLACE INTO conversation_summaries VALUES (?, ?, ?, ?)",
            (
                cid,
                json.dumps([f"file://{cwd}"]),
                "parent-1" if internal else "",
                1 if internal else 0,
            ),
        )
        conn.commit()
        conn.close()
    elif meta_source == "history":
        history = agy_root / "history.jsonl"
        with history.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"workspace": cwd, "conversationId": cid}) + "\n")
    return transcript


def test_parse_agy_session_strips_metadata_and_skips_thinking(settings):
    today = datetime.now(TZ).date()
    transcript = write_agy(
        settings.agy_log_root, "agy-conv-1", today, cwd="/Users/me/personal_agent"
    )
    session = parse_agy_session(transcript, cwd="/Users/me/personal_agent")
    assert session is not None
    assert session.source == "agy"
    assert session.session_id == "agy-conv-1"
    assert session.project == "personal_agent"
    assert [t.text for t in session.user_turns] == [
        "把 agy 会话纳入今日总结",
        "不对，也要改成读取 agy 的 transcript.jsonl",
    ]
    assert [t.text for t in session.assistant_turns] == ["我只改了 pi 的配置路径。"]
    assert session.tools["read_file"] == 1
    assert session.tools["edit_file"] == 1
    all_text = " ".join(t.text for t in session.turns)
    assert "ADDITIONAL_METADATA" not in all_text
    assert "USER_SETTINGS_CHANGE" not in all_text
    assert "should not leak" not in all_text
    assert "tool output noise" not in all_text
    assert "system reminder noise" not in all_text


def test_collect_local_includes_agy_and_localizes_time(logs, settings):
    today = logs
    yesterday = today - timedelta(days=1)
    write_agy(
        settings.agy_log_root,
        "agy-main",
        today,
        cwd="/Users/me/my%20agy%20proj",
        meta_source="db",
        old_day=yesterday,
    )
    write_agy(
        settings.agy_log_root,
        "agy-subagent",
        today,
        cwd="/Users/me/personal_agent",
        internal=True,
        meta_source="db",
    )
    write_agy(
        settings.agy_log_root,
        "agy-hist",
        today,
        cwd="/Users/me/hist_proj",
        meta_source="history",
    )

    sessions = collect_local(
        settings.agent_log_root,
        settings.codex_log_root,
        today,
        TZ,
        agy_root=settings.agy_log_root,
    )
    agy_sessions = [s for s in sessions if s.source == "agy"]
    assert {s.session_id for s in agy_sessions} == {"agy-main", "agy-hist"}

    main = next(s for s in agy_sessions if s.session_id == "agy-main")
    assert main.cwd == "/Users/me/my agy proj"
    assert main.project == "my agy proj"
    assert main.history_turns == 2
    assert main.started_at is not None and main.started_at.strftime("%H:%M") == "10:35"
    assert main.ended_at is not None and main.ended_at.strftime("%H:%M") == "10:38"
    assert "old_tool" not in main.tools and main.tools["read_file"] == 1

    digest = run_digest(settings, today, use_llm=False)
    assert "agy 2 个" in digest.markdown
    assert "my agy proj" in digest.markdown
    assert "今日 10:35–10:38" in digest.markdown
    assert "昨天的旧问题" not in digest.markdown
    assert any(item["source"] == "agy" for item in corrections(digest.sessions))


def test_remote_sessions_include_agy_from_ssh_tar(settings, tmp_path):
    today = datetime.now(TZ).date()
    staging = tmp_path / "staging"
    write_agy(
        staging / ".gemini" / "antigravity-cli",
        "remote-agy-1",
        today,
        cwd="/home/hia/remote-agy-proj",
        meta_source="json",
    )
    buffer = BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for rel in (
            ".gemini/antigravity-cli/brain/remote-agy-1/.system_generated/logs/transcript.jsonl",
            ".gemini/antigravity-cli/cache/conversation_metadata.json",
        ):
            data = (staging / rel).read_bytes()
            info = tarfile.TarInfo(rel)
            info.size = len(data)
            archive.addfile(info, BytesIO(data))

    class Result:
        returncode = 0
        stdout = buffer.getvalue()
        stderr = b""

    sessions, error = fetch_remote_sessions(
        "remote-host", tmp_path / "remote", runner=lambda *a, **k: Result()
    )
    assert error == ""
    assert len(sessions) == 1
    assert sessions[0].source == "agy"
    assert sessions[0].host == "remote-host"
    assert sessions[0].project == "remote-agy-proj"


def test_digest_includes_traffic_section_when_sources_present(logs, settings, monkeypatch):
    from your_assistant.config import load_settings
    from your_assistant.traffic import sync_remote_traffic

    today = logs
    settings.traffic_db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.traffic_db_path)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS traffic_daily ("
        "day TEXT NOT NULL, is_proxied INTEGER NOT NULL, process TEXT NOT NULL, "
        "host TEXT NOT NULL, proxy_node TEXT NOT NULL, rule_group TEXT NOT NULL, "
        "upload_bytes INTEGER NOT NULL DEFAULT 0, download_bytes INTEGER NOT NULL DEFAULT 0, "
        "PRIMARY KEY (day, is_proxied, process, host, proxy_node, rule_group))"
    )
    conn.executemany(
        "INSERT OR REPLACE INTO traffic_daily VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (today.isoformat(), 1, "agy", "aicode.googleapis.com", "🇺🇸 美国 03", "AI", 1024, 4096),
            (today.isoformat(), 0, "RustDesk", "192.0.2.10", "DIRECT", "DIRECT", 500, 1500),
        ],
    )
    conn.commit()
    conn.close()
    monkeypatch.setenv("ASSISTANT_REMOTE_TRAFFIC_HOSTS", "gpu-server")
    settings = load_settings(env_file=Path("/nonexistent/.env"))

    remote_payload = {
        "rows": [
            [today.isoformat(), 1, "curl", "releases.openai.com", "🇺🇸 美国 03", "Proxy", 2048, 8192]
        ]
    }

    class OkResult:
        returncode = 0
        stdout = json.dumps(remote_payload).encode("utf-8")
        stderr = b""

    monkeypatch.setattr(
        "your_assistant.traffic.sync_remote_traffic",
        lambda host, dest, **kwargs: sync_remote_traffic(
            host,
            dest,
            runner=lambda *a, **k: OkResult(),
            **{k: v for k, v in kwargs.items() if k != "runner"},
        ),
    )

    digest = run_digest(settings, today, use_llm=False)
    assert digest.traffic is not None
    assert "## 代理流量" in digest.markdown
    assert "本机" in digest.markdown
    assert "gpu-server" in digest.markdown
    assert "releases.openai.com" in digest.markdown
    assert "已剔除直连/拦截" in digest.markdown
