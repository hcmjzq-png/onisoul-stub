"""Website content only. SQLite never stores or mutates game state."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Any, Iterator


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ContentStore:
    def __init__(self, path: Path, *, preview: bool = False) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("""CREATE TABLE IF NOT EXISTS announcements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL, excerpt TEXT NOT NULL, body TEXT NOT NULL,
                category TEXT NOT NULL, status TEXT NOT NULL,
                pinned INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                published_at TEXT, preview INTEGER NOT NULL DEFAULT 0
            )""")
            con.execute("CREATE INDEX IF NOT EXISTS idx_news_status ON announcements(status, pinned, published_at)")
            if preview and not con.execute("SELECT 1 FROM announcements LIMIT 1").fetchone():
                for title, excerpt, body, category, pinned in PREVIEW_NEWS:
                    stamp = now_iso()
                    con.execute("""INSERT INTO announcements
                        (title, excerpt, body, category, status, pinned, created_at,
                         updated_at, published_at, preview)
                        VALUES (?, ?, ?, ?, 'published', ?, ?, ?, ?, 1)""",
                        (title, excerpt, body, category, pinned, stamp, stamp, stamp))

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.path, timeout=2)
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    def list(self, *, public: bool = False, page: int = 1, size: int = 20,
             category: str = "") -> dict[str, Any]:
        clauses = ["status = 'published'"] if public else []
        args: list[Any] = []
        if category:
            clauses.append("category = ?")
            args.append(category)
        where = "WHERE " + " AND ".join(clauses) if clauses else ""
        with self.connection() as con:
            total = con.execute(f"SELECT COUNT(*) FROM announcements {where}", args).fetchone()[0]
            rows = con.execute(f"""SELECT * FROM announcements {where}
                ORDER BY pinned DESC, COALESCE(published_at, created_at) DESC, id DESC
                LIMIT ? OFFSET ?""", (*args, size, (page - 1) * size)).fetchall()
        return {"items": [dict(row) for row in rows], "total": total, "page": page, "size": size}

    def get(self, ident: int, *, public: bool = False) -> dict[str, Any] | None:
        with self.connection() as con:
            row = con.execute("SELECT * FROM announcements WHERE id = ?" +
                              (" AND status = 'published'" if public else ""), (ident,)).fetchone()
        return dict(row) if row else None

    def save(self, values: dict[str, Any], ident: int | None = None) -> dict[str, Any] | None:
        stamp = now_iso()
        with self.connection() as con:
            old = con.execute("SELECT * FROM announcements WHERE id = ?", (ident,)).fetchone() if ident else None
            if ident is not None and old is None:
                return None
            published = old["published_at"] if old else None
            if values["status"] == "published" and not published:
                published = stamp
            fields = (values["title"], values["excerpt"], values["body"], values["category"],
                      values["status"], int(values["pinned"]), stamp, published)
            if old:
                con.execute("""UPDATE announcements SET title=?, excerpt=?, body=?, category=?,
                    status=?, pinned=?, updated_at=?, published_at=? WHERE id=?""", (*fields, ident))
            else:
                cur = con.execute("""INSERT INTO announcements
                    (title, excerpt, body, category, status, pinned, updated_at, published_at, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""", (*fields, stamp))
                ident = cur.lastrowid
            row = con.execute("SELECT * FROM announcements WHERE id=?", (ident,)).fetchone()
            return dict(row)


PREVIEW_NEWS = (
    ("久别重逢，战国故事再启", "鬼武者魂复刻计划的第一版官网，现已开放本地预览。",
     "欢迎回来。\n\n我们正在逐步复刻鬼武者魂 PC 版的服务端与客户端连接流程，希望让熟悉的战国故事再次延续。\n\n本页面为本地预览版，用于查看官网与管理后台的设计。公告内容可在后台编辑、保存与撤下。\n\n项目仍在开发中，完整游戏流程尚待逐步验证。", "项目动态", 1),
    ("从登录到主城，一步一步找回熟悉的世界", "登录、主城与部分任务已完成服务端回归，更多玩法仍在持续还原。",
     "根据当前项目 README，服务端登录、主城和任务 1～4 的内存回归已通过。\n\n完整真机流程尚未全部验收；接口已经登记或返回 HTTP 200，也不代表对应玩法已经完整实现。\n\n后续将继续围绕真实客户端的请求与资源逐项验证。", "开发日志", 0),
    ("关于本地、局域网与云端连接", "不同连接方式需要各自对应的客户端配置，后续将逐步完善接入说明。",
     "项目支持分别配置本地、局域网服务机与云端服务机的连接方式。\n\n各环境的 hosts、代理目标与客户端启动配置需要相互匹配，请勿混用。\n\n当前官网暂未提供经过确认的公共客户端下载链接；开放下载时会在此发布公告。", "项目动态", 0),
)
