"""读取历史 agent 会话（pi / codex / agy），用于每日复盘。

只读：不修改任何会话文件；只取用户与助手的可见文本，跳过 thinking 与系统提示。
跨天会话按天裁剪（clip_to_window）：只保留当天的轮次与工具调用，历史只记数量。
远程主机（例如你的 2404）通过 `ssh <host> tar` 拉到本地缓存后同样解析；
连不上时记一条 warning，不影响本机复盘。
"""

from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import tarfile
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote, urlparse
from zoneinfo import ZoneInfo

MAX_TURN_CHARS = 2000
# 按天裁剪后再截断（见 clip_to_window）；解析阶段不截断，否则跨天会话会丢掉今天的内容
MAX_TURNS_PER_SESSION = 60
CORRECTION_MARKERS = re.compile(
    r"不对|错了|不要|别把|不是这样|应该|改成|其实我是说|漏了|重新|再改|不准确|没按|又忘|我是说"
)
_AGY_USER_REQUEST_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)
_AGY_META_TAG_RE = re.compile(
    r"<(?:ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|SYSTEM_MESSAGE|ACTIVE_TERMINALS|USER_INFORMATION)>.*?"
    r"</(?:ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|SYSTEM_MESSAGE|ACTIVE_TERMINALS|USER_INFORMATION)>",
    re.DOTALL,
)


@dataclass(frozen=True)
class _AgyMeta:
    cwd: str = ""
    internal: bool = False


@dataclass
class Turn:
    role: str  # user / assistant
    text: str
    at: datetime | None = None


@dataclass
class Session:
    source: str  # pi / codex / agy
    session_id: str
    cwd: str
    path: str
    started_at: datetime | None
    ended_at: datetime | None
    turns: list[Turn] = field(default_factory=list)
    tool_events: list[tuple[datetime | None, str]] = field(default_factory=list)
    host: str = ""
    # 会话最初创建时间；按天裁剪后 started_at 变成当天首轮时间，这里保留原值
    origin_started_at: datetime | None = None
    # 被裁掉的历史轮次数量（只记数，内容不进摘要）
    history_turns: int = 0

    @property
    def tools(self) -> Counter[str]:
        return Counter(name for _, name in self.tool_events)

    @property
    def origin_at(self) -> datetime | None:
        return self.origin_started_at or self.started_at

    @property
    def project(self) -> str:
        name = Path(self.cwd).name if self.cwd else ""
        return name or self.host or "未知项目"

    @property
    def user_turns(self) -> list[Turn]:
        return [turn for turn in self.turns if turn.role == "user" and turn.text]

    @property
    def assistant_turns(self) -> list[Turn]:
        return [turn for turn in self.turns if turn.role == "assistant" and turn.text]


def _parse_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return value if value.tzinfo else value.replace(tzinfo=ZoneInfo("UTC"))


def _clip(text: str) -> str:
    text = re.sub(r"\n{3,}", "\n\n", text or "").strip()
    return text[:MAX_TURN_CHARS]


def _read_jsonl(path: Path):
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue
    except OSError:
        return


def parse_pi_session(path: Path, *, host: str = "") -> Session | None:
    header: dict = {}
    turns: list[Turn] = []
    tool_events: list[tuple[datetime | None, str]] = []
    for event in _read_jsonl(path):
        kind = event.get("type")
        if kind == "session":
            header = event
        elif kind == "message":
            message = event.get("message") or {}
            role = message.get("role")
            if role not in {"user", "assistant"}:
                continue
            texts: list[str] = []
            content = message.get("content")
            if isinstance(content, str):
                texts.append(content)
            elif isinstance(content, list):
                for item in content:
                    if not isinstance(item, dict):
                        continue
                    if item.get("type") == "text":
                        texts.append(str(item.get("text") or ""))
                    elif item.get("type") == "toolCall":
                        tool_events.append(
                            (
                                _parse_dt(event.get("timestamp")),
                                str(item.get("name") or "unknown"),
                            )
                        )
            text = _clip("\n".join(texts))
            if text or role == "user":
                turns.append(Turn(role=role, text=text, at=_parse_dt(event.get("timestamp"))))

    if not turns:
        return None
    started = _parse_dt(header.get("timestamp")) or next((t.at for t in turns if t.at), None)
    ended = next((t.at for t in reversed(turns) if t.at), started)
    return Session(
        source="pi",
        session_id=str(header.get("id") or path.stem),
        cwd=str(header.get("cwd") or ""),
        path=str(path),
        started_at=started,
        ended_at=ended,
        turns=turns,
        tool_events=tool_events,
        host=host,
        origin_started_at=started,
    )


def parse_codex_session(path: Path, *, host: str = "") -> Session | None:
    meta: dict = {}
    turns: list[Turn] = []
    tool_events: list[tuple[datetime | None, str]] = []
    for event in _read_jsonl(path):
        kind = event.get("type")
        payload = event.get("payload") or {}
        if kind == "session_meta":
            meta = payload
        elif kind == "response_item":
            item_type = payload.get("type")
            if item_type == "message" and payload.get("role") in {"user", "assistant"}:
                texts = [
                    str(part.get("text") or "")
                    for part in payload.get("content") or []
                    if isinstance(part, dict)
                    and part.get("type") in {"input_text", "output_text", "text"}
                ]
                text = _clip("\n".join(texts))
                if text:
                    turns.append(
                        Turn(
                            role=str(payload["role"]),
                            text=text,
                            at=_parse_dt(event.get("timestamp")),
                        )
                    )
            elif item_type in {"custom_tool_call", "function_call"}:
                tool_events.append(
                    (_parse_dt(event.get("timestamp")), str(payload.get("name") or "unknown"))
                )

    if not turns:
        return None
    started = _parse_dt(meta.get("timestamp")) or next((t.at for t in turns if t.at), None)
    ended = next((t.at for t in reversed(turns) if t.at), started)
    return Session(
        source="codex",
        session_id=str(meta.get("session_id") or path.stem),
        cwd=str(meta.get("cwd") or ""),
        path=str(path),
        started_at=started,
        ended_at=ended,
        turns=turns,
        tool_events=tool_events,
        host=host,
        origin_started_at=started,
    )


def _uri_to_path(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        return ""
    if value.startswith("file://"):
        parsed = urlparse(value)
        path = unquote(parsed.path or "")
        if parsed.netloc and parsed.netloc != "localhost":
            path = f"/{parsed.netloc}{path}"
        return path
    return value


def _first_uri_path(uris: object) -> str:
    if isinstance(uris, str):
        text = uris.strip()
        if not text:
            return ""
        if text.startswith("["):
            try:
                uris = json.loads(text)
            except json.JSONDecodeError:
                return _uri_to_path(text)
        else:
            return _uri_to_path(text)
    if isinstance(uris, list):
        for item in uris:
            if isinstance(item, str):
                path = _uri_to_path(item)
                if path:
                    return path
    return ""


def _resolve_agy_dirs(agy_root: Path) -> tuple[Path, Path]:
    """同时兼容传 ~/.gemini/antigravity-cli 与 .../antigravity-cli/brain。"""
    if (agy_root / "brain").is_dir():
        return agy_root, agy_root / "brain"
    if agy_root.name == "brain":
        return agy_root.parent, agy_root
    return agy_root, agy_root


def iter_agy_transcripts(agy_root: Path) -> list[tuple[str, Path]]:
    """枚举每个 agy 会话的主 transcript.jsonl，避免与 chunks/ 和 transcript_full 重复。"""
    _, brain_dir = _resolve_agy_dirs(agy_root)
    if not brain_dir.is_dir():
        return []
    found: list[tuple[str, Path]] = []
    for conv_dir in sorted(brain_dir.iterdir()):
        if not conv_dir.is_dir():
            continue
        logs_dir = conv_dir / ".system_generated" / "logs"
        candidate = logs_dir / "transcript.jsonl"
        if not candidate.is_file():
            candidate = logs_dir / "transcript_full.jsonl"
        if candidate.is_file():
            found.append((conv_dir.name, candidate))
    return found


def _load_agy_metadata(base_dir: Path) -> dict[str, _AgyMeta]:
    """只读聚合 agy 的工作区目录与内部/子代理标记（DB 优先，JSON/JSONL 兜底）。"""
    meta: dict[str, _AgyMeta] = {}

    def merge(cid: str, *, cwd: str = "", internal: bool = False) -> None:
        key = (cid or "").strip()
        if not key:
            return
        prev = meta.get(key, _AgyMeta())
        meta[key] = _AgyMeta(cwd=cwd or prev.cwd, internal=prev.internal or internal)

    history_path = base_dir / "history.jsonl"
    if history_path.is_file():
        for entry in _read_jsonl(history_path):
            if isinstance(entry, dict):
                merge(
                    str(entry.get("conversationId") or ""),
                    cwd=_uri_to_path(str(entry.get("workspace") or "")),
                )

    last_path = base_dir / "cache" / "last_conversations.json"
    if last_path.is_file():
        try:
            last_map = json.loads(last_path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            last_map = {}
        if isinstance(last_map, dict):
            for workspace, cid in last_map.items():
                if isinstance(workspace, str) and isinstance(cid, str):
                    merge(cid, cwd=_uri_to_path(workspace))

    meta_path = base_dir / "cache" / "conversation_metadata.json"
    if meta_path.is_file():
        try:
            payload = json.loads(meta_path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            payload = {}
        convs = payload.get("conversations") if isinstance(payload, dict) else None
        if isinstance(convs, dict):
            for cid, entry in convs.items():
                if not isinstance(entry, dict):
                    continue
                summary = entry.get("summary") or {}
                if not isinstance(summary, dict):
                    summary = {}
                merge(
                    str(cid),
                    cwd=_first_uri_path(summary.get("WorkspaceURIs")),
                    internal=bool(entry.get("is_internal") or summary.get("Internal")),
                )

    db_path = base_dir / "conversation_summaries.db"
    if db_path.is_file():
        conn: sqlite3.Connection | None = None
        try:
            conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=2.0)
            conn.execute("PRAGMA query_only = ON")
            columns = {
                row[1]
                for row in conn.execute("PRAGMA table_info(conversation_summaries)").fetchall()
            }
            if "conversation_id" in columns:
                want = [
                    col
                    for col in (
                        "conversation_id",
                        "workspace_uris",
                        "parent_conversation_id",
                        "nesting_depth",
                    )
                    if col in columns
                ]
                query = f"SELECT {', '.join(want)} FROM conversation_summaries"
                for row in conn.execute(query).fetchall():
                    record = dict(zip(want, row, strict=False))
                    parent_id = str(record.get("parent_conversation_id") or "").strip()
                    depth = record.get("nesting_depth") or 0
                    merge(
                        str(record.get("conversation_id") or ""),
                        cwd=_first_uri_path(record.get("workspace_uris")),
                        internal=bool(parent_id or (isinstance(depth, int) and depth > 0)),
                    )
        except (sqlite3.Error, OSError):
            pass
        finally:
            if conn is not None:
                conn.close()

    return meta


def _extract_agy_user_text(raw: str) -> str:
    matches = [chunk.strip() for chunk in _AGY_USER_REQUEST_RE.findall(raw or "") if chunk.strip()]
    if matches:
        return _clip("\n".join(matches))
    cleaned = _AGY_META_TAG_RE.sub("", raw or "")
    return _clip(cleaned)


def parse_agy_session(
    path: Path, *, host: str = "", cwd: str = "", session_id: str = ""
) -> Session | None:
    turns: list[Turn] = []
    tool_events: list[tuple[datetime | None, str]] = []
    for event in _read_jsonl(path):
        kind = event.get("type")
        at = _parse_dt(event.get("created_at"))
        if kind == "USER_INPUT":
            source = event.get("source")
            if source not in {None, "", "USER_EXPLICIT", "USER"}:
                continue
            text = _extract_agy_user_text(str(event.get("content") or ""))
            if text:
                turns.append(Turn(role="user", text=text, at=at))
        elif kind == "PLANNER_RESPONSE":
            tool_calls = event.get("tool_calls")
            if isinstance(tool_calls, list):
                for item in tool_calls:
                    if isinstance(item, dict):
                        tool_events.append((at, str(item.get("name") or "unknown")))
            content = event.get("content")
            if isinstance(content, str):
                text = _clip(content)
            elif isinstance(content, list):
                texts = [
                    str(part.get("text") or "")
                    for part in content
                    if isinstance(part, dict) and part.get("type") in {"text", "output_text"}
                ]
                text = _clip("\n".join(texts))
            else:
                text = ""
            if text:
                turns.append(Turn(role="assistant", text=text, at=at))

    if not turns:
        return None
    if not session_id:
        if (
            len(path.parents) >= 3
            and path.parent.name == "logs"
            and path.parents[1].name == ".system_generated"
        ):
            session_id = path.parents[2].name
        else:
            session_id = path.stem
    started = next((t.at for t in turns if t.at), None)
    ended = next((t.at for t in reversed(turns) if t.at), started)
    return Session(
        source="agy",
        session_id=session_id,
        cwd=cwd,
        path=str(path),
        started_at=started,
        ended_at=ended,
        turns=turns,
        tool_events=tool_events,
        host=host,
        origin_started_at=started,
    )


def _collect_agy_sessions(agy_root: Path, *, host: str = "") -> list[Session]:
    base_dir, _ = _resolve_agy_dirs(agy_root)
    metadata = _load_agy_metadata(base_dir)
    sessions: list[Session] = []
    for cid, path in iter_agy_transcripts(agy_root):
        info = metadata.get(cid, _AgyMeta())
        if info.internal:
            continue
        session = parse_agy_session(path, host=host, cwd=info.cwd, session_id=cid)
        if session:
            sessions.append(session)
    return sessions


def clip_to_window(session: Session, start: datetime, end: datetime) -> Session | None:
    """把会话裁到 [start, end)：只保留窗口内的轮次与工具调用。

    跨天会话只取当天的部分，历史轮次仅保留数量（history_turns），内容不进入摘要。
    窗口内一轮都没有时返回 None。无时间戳的轮次只在会话创建于窗口内时算作窗口内。
    """
    born_inside = bool(session.started_at and start <= session.started_at < end)

    def inside(at: datetime | None) -> bool:
        return born_inside if at is None else start <= at < end

    tz = start.tzinfo

    def localize(at: datetime | None) -> datetime | None:
        return at.astimezone(tz) if (at and tz) else at

    turns = [replace(turn, at=localize(turn.at)) for turn in session.turns if inside(turn.at)]
    if not turns:
        return None
    first = next((turn.at for turn in turns if turn.at), localize(session.started_at))
    last = next((turn.at for turn in reversed(turns) if turn.at), first)
    return replace(
        session,
        turns=turns[:MAX_TURNS_PER_SESSION],
        tool_events=[(localize(at), name) for at, name in session.tool_events if inside(at)],
        started_at=first,
        ended_at=last,
        origin_started_at=localize(session.origin_at),
        history_turns=len(session.turns) - len(turns),
    )


def collect_local(
    pi_root: Path,
    codex_root: Path,
    day: date,
    tz: ZoneInfo,
    agy_root: Path | None = None,
) -> list[Session]:
    start = datetime.combine(day, time.min, tzinfo=tz)
    end = start + timedelta(days=1)
    sessions: list[Session] = []
    for path in sorted(pi_root.rglob("*.jsonl")):
        session = parse_pi_session(path)
        if session:
            clipped = clip_to_window(session, start, end)
            if clipped:
                sessions.append(clipped)
    for path in sorted(codex_root.rglob("*.jsonl")):
        session = parse_codex_session(path)
        if session:
            clipped = clip_to_window(session, start, end)
            if clipped:
                sessions.append(clipped)
    if agy_root is not None:
        for session in _collect_agy_sessions(agy_root):
            clipped = clip_to_window(session, start, end)
            if clipped:
                sessions.append(clipped)
    return sessions


def fetch_remote_sessions(
    host: str, destination: Path, *, timeout: float = 120.0, runner=None
) -> tuple[list[Session], str]:
    """把远端 pi/codex/agy 会话目录 tar 到本地缓存。返回 (未过滤的会话, 错误信息)。"""
    remote_script = (
        "{ "
        "[ -d .pi/agent/sessions ] && find .pi/agent/sessions -name '*.jsonl' -mtime -3 -print0; "
        "[ -d .codex/sessions ] && find .codex/sessions -name '*.jsonl' -mtime -3 -print0; "
        "[ -d .gemini/antigravity-cli/brain ] && "
        "find .gemini/antigravity-cli/brain -path '*/.system_generated/logs/transcript.jsonl' "
        "-mtime -3 -print0; "
        "for f in .gemini/antigravity-cli/cache/conversation_metadata.json "
        ".gemini/antigravity-cli/cache/last_conversations.json "
        ".gemini/antigravity-cli/history.jsonl; do "
        '[ -f "$f" ] && find "$f" -maxdepth 0 -print0; '
        "done; "
        "} | tar --null -T - -cf - 2>/dev/null"
    )
    command = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        f"ConnectTimeout={int(min(20, timeout))}",
        host,
        remote_script,
    ]
    runner = runner or subprocess.run
    try:
        completed = runner(command, capture_output=True, timeout=timeout)
    except Exception as exc:  # noqa: BLE001 - 远程不可达是常态，不能影响本机复盘
        return [], f"{host}: {type(exc).__name__}: {exc}"
    if completed.returncode != 0:
        detail = (completed.stderr or b"").decode("utf-8", "replace")[:160]
        return [], f"{host}: 退出码 {completed.returncode} {detail}".strip()
    try:
        with tarfile.open(fileobj=BytesIO(completed.stdout), mode="r:") as archive:
            archive.extractall(destination, filter="data")
    except (tarfile.TarError, OSError) as exc:
        return [], f"{host}: 解包失败 {type(exc).__name__}: {exc}"

    sessions: list[Session] = []
    pi_root = destination / ".pi" / "agent" / "sessions"
    codex_root = destination / ".codex" / "sessions"
    agy_root = destination / ".gemini" / "antigravity-cli"
    for path in sorted(pi_root.rglob("*.jsonl")):
        session = parse_pi_session(path, host=host)
        if session:
            sessions.append(session)
    for path in sorted(codex_root.rglob("*.jsonl")):
        session = parse_codex_session(path, host=host)
        if session:
            sessions.append(session)
    sessions.extend(_collect_agy_sessions(agy_root, host=host))
    return sessions, ""


def corrections(sessions: list[Session]) -> list[dict[str, str]]:
    """找出"用户纠正助手"的回合，并保留上一轮助手的说法作为上下文。"""
    found: list[dict[str, str]] = []
    for session in sessions:
        previous_assistant = ""
        for turn in session.turns:
            if turn.role == "assistant":
                if turn.text:
                    previous_assistant = turn.text
                continue
            if turn.text and CORRECTION_MARKERS.search(turn.text):
                found.append(
                    {
                        "project": session.project,
                        "source": session.source,
                        "agent_said": previous_assistant[:400],
                        "user_said": turn.text[:400],
                    }
                )
    return found
