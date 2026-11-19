"""Bounded, cached telemetry. Game database access is read-only."""
from __future__ import annotations

from collections import Counter, deque
from functools import lru_cache
from pathlib import Path
import os
import shutil
import socket
import threading
import time
from typing import Any

import psutil

from app import config


@lru_cache(maxsize=1)
def protocol_coverage() -> dict[str, Any]:
    from app.main import build_registry
    registry = build_registry()
    groups: Counter[str] = Counter()
    dedicated = 0
    for api, handler in registry._handlers.items():
        if handler.__module__ == "app.business.placeholders":
            groups[api.split("/")[0]] += 1
        else:
            dedicated += 1
    return {"registered": len(registry.known()), "dedicated": dedicated,
            "placeholders": sum(groups.values()), "groups": dict(groups.most_common(8)),
            "note": "专用处理器数量仅表示路由实现覆盖，不代表玩法完成度。"}


def game_connection():
    import pymysql
    cfg = config.load_config().db
    return pymysql.connect(
        host=cfg.host, port=cfg.port, database=cfg.name,
        user=os.getenv("ONI_PORTAL_DB_USER", cfg.user),
        password=os.getenv("ONI_PORTAL_DB_PASSWORD", cfg.password),
        charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor,
        autocommit=False, connect_timeout=2, read_timeout=2, write_timeout=2,
    )


def game_summary() -> dict[str, Any]:
    result: dict[str, Any] = {"connected": False, "registered_accounts": None,
                              "players": None, "active_players": None, "note": "游戏数据库未连接"}
    try:
        with game_connection() as con:
            with con.cursor() as cur:
                cur.execute("SET SESSION MAX_EXECUTION_TIME=1500")
                cur.execute("START TRANSACTION READ ONLY")
                queries = {
                    "registered_accounts": ("SELECT COUNT(*) AS n FROM users", ()),
                    "players": ("SELECT COUNT(*) AS n FROM players", ()),
                    "active_players": ("SELECT COUNT(DISTINCT player_id) AS n FROM sessions "
                                       "WHERE last_seen >= %s AND expires_at > %s", (time.time() - 300, time.time())),
                }
                missing = []
                for key, (sql, args) in queries.items():
                    try:
                        cur.execute(sql, args)
                        result[key] = int(cur.fetchone()["n"])
                    except Exception:
                        missing.append(key)
                con.rollback()
                result.update(connected=True, note=("部分数据表不可用" if missing else
                    "近期活跃：最近 5 分钟内有有效会话请求的去重角色数，不等同精确在线人数。"))
    except Exception:
        pass  # Never expose credentials, connection details, or pretend that unknown counts are zero.
    return result


def player_page(search: str, page: int, size: int = 20) -> dict[str, Any]:
    text = search.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    where = "WHERE a.account_key LIKE %s ESCAPE '!' OR a.player_id LIKE %s ESCAPE '!'" if text else ""
    args = (f"%{text}%", f"%{text}%") if text else ()
    with game_connection() as con:
        with con.cursor() as cur:
            cur.execute("SET SESSION MAX_EXECUTION_TIME=1500")
            cur.execute("START TRANSACTION READ ONLY")
            cur.execute(f"SELECT COUNT(*) AS n FROM accounts a {where}", args)
            total = cur.fetchone()["n"]
            cur.execute(f"""SELECT a.account_key, a.player_id, a.created_at, a.last_seen,
                p.updated_at FROM accounts a LEFT JOIN players p ON a.player_id=p.player_id
                {where} ORDER BY a.last_seen DESC LIMIT %s OFFSET %s""", (*args, size, (page - 1) * size))
            rows = list(cur.fetchall())
        con.rollback()
    return {"items": rows, "total": total, "page": page, "size": size}


def port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.3):
            return True
    except OSError:
        return False


class Telemetry:
    def __init__(self, data_dir: Path, *, preview: bool) -> None:
        self.data_dir, self.preview = data_dir, preview
        self.started = time.time()
        self.lock = threading.Lock()
        self.cached_at = 0.0
        self.cached: dict[str, Any] = {}
        self.history: deque[dict[str, Any]] = deque(maxlen=60)
        self.last_cpu = self.cpu_clock()

    @staticmethod
    def cpu_clock() -> tuple[float, float]:
        values = psutil.cpu_times()
        # guest time is already included in user/nice on Linux.
        total = sum(values) - getattr(values, "guest", 0) - getattr(values, "guest_nice", 0)
        idle = values.idle + getattr(values, "iowait", 0)
        return total, idle

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            if self.cached and time.monotonic() - self.cached_at < 15:
                return self.cached
            memory = psutil.virtual_memory()
            disk = shutil.disk_usage(self.data_dir)
            cpu = self.cpu_clock()
            elapsed, idle = cpu[0] - self.last_cpu[0], cpu[1] - self.last_cpu[1]
            cpu_percent = round(max(0, min(100, (1 - idle / elapsed) * 100)), 1) if elapsed > 0 else 0
            self.last_cpu = cpu
            system = {
                "cpu_percent": cpu_percent,
                "cpu_cores": psutil.cpu_count(), "memory_percent": memory.percent,
                "memory_total_mb": round(memory.total / 1024**2),
                "memory_available_mb": round(memory.available / 1024**2),
                "process_mb": round(psutil.Process().memory_info().rss / 1024**2, 1),
                "disk_percent": round(disk.used / disk.total * 100, 1),
                "uptime_seconds": int(time.time() - self.started),
            }
            self.history.append({"time": time.time(), "cpu": system["cpu_percent"],
                                 "memory": system["memory_percent"]})
            self.cached = {
                "sampled_at": time.time(), "environment": "local_preview" if self.preview else "server",
                "system": system, "game": game_summary(), "coverage": protocol_coverage(),
                "services": {
                    "proxy80": port_open(os.getenv("ONI_PORTAL_PROXY_HOST", "127.0.0.1"),
                                         int(os.getenv("ONI_PORTAL_PROXY_PORT", "80"))),
                    "stub": port_open(os.getenv("STUB_HOST", "127.0.0.1"), int(os.getenv("STUB_PORT", "18080"))),
                },
                "history": list(self.history),
            }
            self.cached_at = time.monotonic()
            return self.cached
