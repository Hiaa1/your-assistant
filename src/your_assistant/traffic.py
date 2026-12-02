"""读取并汇总本机与远程主机的 Clash Verge (Mihomo) 代理转发流量。

- 只读访问本机 SQLite (`?mode=ro`)；远程主机通过 `ssh <host> python3 -c ...` 只读查询并落盘缓存。
- 远程不可达时保留最近一次缓存并标记 stale，不阻塞页面也不影响本机统计。
"""

from __future__ import annotations

import json
import os
import shlex
import sqlite3
import subprocess
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import Settings

REMOTE_QUERY_SCRIPT = "\n".join(
    [
        "import json, os, sqlite3, sys",
        "from pathlib import Path",
        "p = Path(os.path.expanduser(sys.argv[1]))",
        "cutoff = sys.argv[2]",
        "if not p.is_file():",
        "    sys.stderr.write(f'missing db: {p}\\n')",
        "    sys.exit(2)",
        "c = sqlite3.connect(f'{p.resolve().as_uri()}?mode=ro', uri=True, timeout=5.0)",
        "c.execute('PRAGMA query_only=ON')",
        "rows = c.execute(",
        "    'SELECT day, is_proxied, process, host, proxy_node, rule_group, '",
        "    'upload_bytes, download_bytes FROM traffic_daily WHERE day >= ?',",
        "    (cutoff,),",
        ").fetchall()",
        "c.close()",
        "print(json.dumps({'rows': [list(r) for r in rows]}, ensure_ascii=False))",
    ]
)


def fmt_bytes(num_bytes: int) -> str:
    """按 1024 进制格式化字节数。"""
    units = ("B", "KB", "MB", "GB", "TB")
    val = float(max(0, int(num_bytes)))
    for unit in units:
        if val < 1024.0 or unit == units[-1]:
            return f"{val:.2f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{int(num_bytes)} B"


@dataclass(frozen=True)
class TrafficRow:
    day: str
    is_proxied: int
    process: str
    host: str
    proxy_node: str
    rule_group: str
    upload_bytes: int
    download_bytes: int
    machine: str


@dataclass(frozen=True)
class TrafficItem:
    name: str
    upload: int
    download: int
    total: int
    pct: float


@dataclass(frozen=True)
class MachineTraffic:
    name: str
    label: str
    upload: int
    download: int
    total: int
    direct_total: int
    pct: float
    available: bool
    stale: bool
    synced_at: str
    error: str
    top_processes: list[TrafficItem] = field(default_factory=list)
    top_hosts: list[TrafficItem] = field(default_factory=list)
    top_nodes: list[TrafficItem] = field(default_factory=list)


@dataclass(frozen=True)
class DayPoint:
    day: str
    upload: int
    download: int
    total: int
    by_machine: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class TrafficReport:
    day: date
    upload: int
    download: int
    total: int
    direct_total: int
    machines: list[MachineTraffic] = field(default_factory=list)
    top_processes: list[TrafficItem] = field(default_factory=list)
    top_hosts: list[TrafficItem] = field(default_factory=list)
    top_nodes: list[TrafficItem] = field(default_factory=list)
    trend_7d: list[DayPoint] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _atomic_write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _rows_from_tuples(raw_rows: list, machine: str) -> list[TrafficRow]:
    rows: list[TrafficRow] = []
    for item in raw_rows:
        if not isinstance(item, (list, tuple)) or len(item) < 8:
            continue
        try:
            rows.append(
                TrafficRow(
                    day=str(item[0]),
                    is_proxied=int(item[1]),
                    process=str(item[2]),
                    host=str(item[3]),
                    proxy_node=str(item[4]),
                    rule_group=str(item[5]),
                    upload_bytes=int(item[6] or 0),
                    download_bytes=int(item[7] or 0),
                    machine=machine,
                )
            )
        except (TypeError, ValueError):
            continue
    return rows


def read_local_traffic_rows(
    db_path: Path, start_day: date, end_day: date, *, machine: str = "local"
) -> tuple[list[TrafficRow], bool, str]:
    """只读查询本地 clash-traffic SQLite 数据库。"""
    if not db_path.is_file():
        return [], False, f"本机数据库未找到：{db_path}"
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=2.0)
        conn.execute("PRAGMA query_only = ON")
        raw_rows = conn.execute(
            """
            SELECT day, is_proxied, process, host, proxy_node,
                   rule_group, upload_bytes, download_bytes
            FROM traffic_daily
            WHERE day BETWEEN ? AND ?
            """,
            (start_day.isoformat(), end_day.isoformat()),
        ).fetchall()
        return _rows_from_tuples(raw_rows, machine), True, ""
    except (sqlite3.Error, OSError) as exc:
        return [], False, f"本机数据库读取失败：{type(exc).__name__}: {exc}"
    finally:
        if conn is not None:
            conn.close()


def sync_remote_traffic(
    host: str,
    destination: Path,
    *,
    remote_db: str = "~/.local/share/clash-traffic/traffic.db",
    days: int = 30,
    timeout: float = 20.0,
    runner=None,
) -> tuple[bool, str]:
    """通过 SSH 只读查询远端 traffic.db 并原子写入本地缓存。"""
    cutoff = (date.today() - timedelta(days=max(1, days) - 1)).isoformat()
    remote_cmd = (
        f"python3 -c {shlex.quote(REMOTE_QUERY_SCRIPT)} "
        f"{shlex.quote(remote_db)} {shlex.quote(cutoff)}"
    )
    command = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=10",
        host,
        remote_cmd,
    ]
    runner = runner or subprocess.run
    cache_path = destination / "traffic_cache.json"
    status_path = destination / "traffic_status.json"
    prev_status = _read_json(status_path) or {}
    prev_synced_at = str(prev_status.get("synced_at") or "")
    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")

    def fail(reason: str) -> tuple[bool, str]:
        _atomic_write_json(
            status_path,
            {
                "host": host,
                "ok": False,
                "synced_at": prev_synced_at,
                "checked_at": now_iso,
                "error": reason,
            },
        )
        return False, reason

    try:
        completed = runner(command, capture_output=True, timeout=timeout)
    except Exception as exc:  # noqa: BLE001 - 远程不可达是常态，降级保留旧缓存
        return fail(f"{host}: {type(exc).__name__}: {exc}")

    if completed.returncode != 0:
        detail = (completed.stderr or b"").decode("utf-8", "replace").strip()[:160]
        return fail(f"{host}: 退出码 {completed.returncode} {detail}".strip())

    try:
        stdout = (completed.stdout or b"").decode("utf-8", "replace")
        payload = json.loads(stdout)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return fail(f"{host}: 返回 JSON 无效 {exc}")

    if not isinstance(payload, dict) or not isinstance(payload.get("rows"), list):
        return fail(f"{host}: 返回结构异常")

    _atomic_write_json(
        cache_path,
        {
            "host": host,
            "synced_at": now_iso,
            "rows": payload["rows"],
        },
    )
    _atomic_write_json(
        status_path,
        {
            "host": host,
            "ok": True,
            "synced_at": now_iso,
            "checked_at": now_iso,
            "error": "",
        },
    )
    return True, ""


def sync_all_remote_traffic(settings: Settings, *, runner=None) -> list[str]:
    """同步配置中的所有远端主机流量缓存，返回 warning 列表。"""
    warnings: list[str] = []
    for host in settings.remote_traffic_hosts:
        ok, error = sync_remote_traffic(
            host,
            settings.data_dir / "remote" / host,
            remote_db=settings.remote_traffic_db,
            runner=runner,
        )
        if not ok and error:
            warnings.append(error)
    return warnings


def load_remote_cached_rows(
    host: str, destination: Path, start_day: date, end_day: date
) -> tuple[list[TrafficRow], bool, bool, str, str]:
    """读取本地保存的远端流量缓存。返回 (rows, available, stale, synced_at, error)。"""
    cache = _read_json(destination / "traffic_cache.json")
    status = _read_json(destination / "traffic_status.json") or {}
    synced_at = str((cache or {}).get("synced_at") or status.get("synced_at") or "")
    error = str(status.get("error") or "")

    if cache is None or not isinstance(cache.get("rows"), list):
        return [], False, False, synced_at, error or f"{host}: 尚未同步流量"

    start_iso = start_day.isoformat()
    end_iso = end_day.isoformat()
    all_rows = _rows_from_tuples(cache["rows"], host)
    filtered = [row for row in all_rows if start_iso <= row.day <= end_iso]
    stale = status.get("ok") is False
    return filtered, True, stale, synced_at, error


def _aggregate_dim(rows: list[TrafficRow], attr: str, total: int, limit: int) -> list[TrafficItem]:
    buckets: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for row in rows:
        key = getattr(row, attr) or "(unknown)"
        buckets[key][0] += row.upload_bytes
        buckets[key][1] += row.download_bytes
    ordered = sorted(buckets.items(), key=lambda item: item[1][0] + item[1][1], reverse=True)
    items: list[TrafficItem] = []
    for name, (up, dn) in ordered[:limit]:
        subtotal = up + dn
        pct = round(subtotal * 100.0 / total, 1) if total > 0 else 0.0
        items.append(TrafficItem(name=name, upload=up, download=dn, total=subtotal, pct=pct))
    return items


def _sum_rows(rows: list[TrafficRow]) -> tuple[int, int, int]:
    up = sum(row.upload_bytes for row in rows)
    dn = sum(row.download_bytes for row in rows)
    return up, dn, up + dn


def has_traffic_sources(settings: Settings) -> bool:
    """是否存在任何可用流量源（本地库存在或配置了远端主机）。"""
    return settings.traffic_db_path.is_file() or bool(settings.remote_traffic_hosts)


def load_traffic_report(
    settings: Settings,
    day: date,
    *,
    include_direct: bool = False,
    top_n: int = 10,
    trend_days: int = 7,
    refresh_remote: bool = False,
    runner=None,
) -> TrafficReport:
    """汇总本机与所有远端主机的流量报告（含指定日明细与最近 N 天趋势）。"""
    warnings: list[str] = []
    if refresh_remote and settings.remote_traffic_hosts:
        warnings.extend(sync_all_remote_traffic(settings, runner=runner))

    span_days = max(1, trend_days)
    start_day = day - timedelta(days=span_days - 1)
    day_iso = day.isoformat()

    raw_sources: list[tuple[str, str, list[TrafficRow], bool, bool, str, str]] = []

    local_rows, local_ok, local_err = read_local_traffic_rows(
        settings.traffic_db_path, start_day, day, machine="local"
    )
    local_synced = (
        datetime.now(ZoneInfo(settings.timezone)).isoformat(timespec="seconds") if local_ok else ""
    )
    if not local_ok and local_err and settings.traffic_db_path.exists():
        warnings.append(local_err)
    raw_sources.append(
        (
            "local",
            "本机",
            local_rows,
            local_ok,
            False,
            local_synced,
            local_err if not local_ok else "",
        )
    )

    for host in settings.remote_traffic_hosts:
        dest = settings.data_dir / "remote" / host
        r_rows, r_ok, r_stale, r_synced, r_err = load_remote_cached_rows(host, dest, start_day, day)
        if r_err and r_err not in warnings:
            warnings.append(r_err)
        raw_sources.append((host, host, r_rows, r_ok, r_stale, r_synced, r_err))

    all_day_counted: list[TrafficRow] = []
    direct_total = 0
    machine_drafts: list[
        tuple[str, str, int, int, int, int, bool, bool, str, str, list[TrafficRow]]
    ] = []

    for name, label, rows, available, stale, synced_at, error in raw_sources:
        day_rows = [row for row in rows if row.day == day_iso]
        counted = day_rows if include_direct else [row for row in day_rows if row.is_proxied == 1]
        direct_rows = [row for row in day_rows if row.is_proxied == 0]
        m_up, m_dn, m_tot = _sum_rows(counted)
        _, _, m_direct = _sum_rows(direct_rows)
        direct_total += m_direct
        all_day_counted.extend(counted)
        machine_drafts.append(
            (name, label, m_up, m_dn, m_tot, m_direct, available, stale, synced_at, error, counted)
        )

    grand_up, grand_dn, grand_total = _sum_rows(all_day_counted)

    machines: list[MachineTraffic] = []
    for (
        name,
        label,
        m_up,
        m_dn,
        m_tot,
        m_direct,
        available,
        stale,
        synced_at,
        error,
        counted,
    ) in machine_drafts:
        pct = round(m_tot * 100.0 / grand_total, 1) if grand_total > 0 else 0.0
        machines.append(
            MachineTraffic(
                name=name,
                label=label,
                upload=m_up,
                download=m_dn,
                total=m_tot,
                direct_total=m_direct,
                pct=pct,
                available=available,
                stale=stale,
                synced_at=synced_at,
                error=error,
                top_processes=_aggregate_dim(counted, "process", m_tot, top_n),
                top_hosts=_aggregate_dim(counted, "host", m_tot, top_n),
                top_nodes=_aggregate_dim(counted, "proxy_node", m_tot, top_n),
            )
        )

    trend_by_day: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for name, _label, rows, _avail, _stale, _synced, _err in raw_sources:
        for row in rows:
            if not include_direct and row.is_proxied != 1:
                continue
            trend_by_day[row.day][name][0] += row.upload_bytes
            trend_by_day[row.day][name][1] += row.download_bytes

    trend_7d: list[DayPoint] = []
    for offset in range(span_days):
        cursor = (start_day + timedelta(days=offset)).isoformat()
        per_machine = trend_by_day.get(cursor, {})
        day_up = sum(vals[0] for vals in per_machine.values())
        day_dn = sum(vals[1] for vals in per_machine.values())
        by_machine = {name: vals[0] + vals[1] for name, vals in per_machine.items()}
        trend_7d.append(
            DayPoint(
                day=cursor,
                upload=day_up,
                download=day_dn,
                total=day_up + day_dn,
                by_machine=by_machine,
            )
        )

    return TrafficReport(
        day=day,
        upload=grand_up,
        download=grand_dn,
        total=grand_total,
        direct_total=direct_total,
        machines=machines,
        top_processes=_aggregate_dim(all_day_counted, "process", grand_total, top_n),
        top_hosts=_aggregate_dim(all_day_counted, "host", grand_total, top_n),
        top_nodes=_aggregate_dim(all_day_counted, "proxy_node", grand_total, top_n),
        trend_7d=trend_7d,
        warnings=warnings,
    )


def render_traffic_markdown(report: TrafficReport, *, top_n: int = 5) -> list[str]:
    """把当日代理流量摘要渲染成每日复盘里的 Markdown 小节。"""
    lines = [
        "## 代理流量",
        "",
        f"- **总计**：{fmt_bytes(report.total)}"
        f"（上传 {fmt_bytes(report.upload)} / 下载 {fmt_bytes(report.download)}）",
    ]
    for machine in report.machines:
        if not machine.available and machine.total == 0:
            lines.append(f"- **{machine.label}**：未连接（{machine.error or '无数据'}）")
            continue
        suffix = "（缓存，远程离线）" if machine.stale else ""
        lines.append(
            f"- **{machine.label}**：{fmt_bytes(machine.total)}（{machine.pct:.1f}%，"
            f"↑ {fmt_bytes(machine.upload)} / ↓ {fmt_bytes(machine.download)}）{suffix}"
        )
    if report.top_processes:
        procs = "；".join(
            f"`{item.name}` {fmt_bytes(item.total)} ({item.pct:.1f}%)"
            for item in report.top_processes[:top_n]
        )
        lines.append(f"- **Top 进程**：{procs}")
    if report.top_hosts:
        hosts = "；".join(
            f"`{item.name}` {fmt_bytes(item.total)} ({item.pct:.1f}%)"
            for item in report.top_hosts[:top_n]
        )
        lines.append(f"- **Top 域名**：{hosts}")
    if report.top_nodes:
        nodes = "；".join(
            f"{item.name} {fmt_bytes(item.total)} ({item.pct:.1f}%)"
            for item in report.top_nodes[:top_n]
        )
        lines.append(f"- **Top 节点**：{nodes}")
    if report.direct_total > 0:
        lines.append(f"- **已剔除直连/拦截**：{fmt_bytes(report.direct_total)}")
    lines.append("")
    return lines
