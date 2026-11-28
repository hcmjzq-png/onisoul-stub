"""MySQL 连接层（pymysql，延迟导入以便无依赖时仍可跑协议层单测）。

连接参数来自环境变量（见 app.config.DBConfig），密码不硬编码。
"""
from __future__ import annotations

import contextlib
import os
import threading
import time
from contextvars import ContextVar
from typing import Iterator

from app import config, paths

_active_connection: ContextVar[bool] = ContextVar("oni_database_transaction", default=False)
DEFAULT_POOL_SIZE = 16
MAX_POOL_SIZE = 128


class ConnectionPoolTimeout(TimeoutError):
    """No connection lease was obtained; no SQL in this transaction was run."""


def _configured_pool_size() -> int:
    try:
        size = int(os.environ.get("ONI_DB_POOL_SIZE", str(DEFAULT_POOL_SIZE)))
    except (ValueError, TypeError):
        return DEFAULT_POOL_SIZE
    return size if 1 <= size <= MAX_POOL_SIZE else DEFAULT_POOL_SIZE


class ConnectionPool:
    """Bounded exclusive leases. Reconnect only BEFORE a transaction begins."""
    def __init__(self, maximum: int = 16, timeout: float = 8.0) -> None:
        if maximum < 1:
            raise ValueError("connection pool maximum must be positive")
        self.maximum, self.timeout = maximum, timeout
        self.condition = threading.Condition()
        self.idle: list[tuple[object, object]] = []
        self.total = 0

    @staticmethod
    def _close(con) -> None:
        try:
            con.close()
        except Exception:
            pass

    def acquire(self, key, factory):
        deadline = time.monotonic() + self.timeout
        while True:
            con = None
            with self.condition:
                while self.idle:
                    old_key, candidate = self.idle.pop()
                    if old_key == key:
                        con = candidate
                        break
                    self._close(candidate)
                    self.total -= 1
                if con is None:
                    if self.total < self.maximum:
                        self.total += 1
                        break
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise ConnectionPoolTimeout("database connection pool exhausted")
                    self.condition.wait(remaining)
                    continue
            try:
                con.ping(reconnect=False)
                return con
            except Exception:
                self.discard(con)
                if time.monotonic() >= deadline:
                    raise ConnectionPoolTimeout("database connection pool reconnect timed out")
        try:
            return factory()
        except BaseException:
            with self.condition:
                self.total -= 1
                self.condition.notify()
            raise

    def discard(self, con) -> None:
        self._close(con)
        with self.condition:
            self.total -= 1
            self.condition.notify()

    def release(self, key, con) -> None:
        with self.condition:
            self.idle.append((key, con))
            self.condition.notify()

    def close_idle(self) -> None:
        with self.condition:
            for _, con in self.idle:
                self._close(con)
                self.total -= 1
            self.idle.clear()
            self.condition.notify_all()


_pool = ConnectionPool(maximum=_configured_pool_size())


def duplicate_player_name(exc: BaseException) -> bool:
    """Recognize only the dedicated name index, not unrelated SQL failures."""
    try:
        from pymysql.err import IntegrityError
    except ImportError:
        return False
    return (isinstance(exc, IntegrityError) and exc.args[0] == 1062
            and "uk_players_username" in str(exc.args[1]))


def retryable_transaction_error(exc: BaseException) -> bool:
    """Only a known InnoDB rollback/lock timeout is safe to retry as a whole.

    Connection loss (including loss during COMMIT) has an unknown outcome and
    must never be transparently replayed.
    """
    try:
        from pymysql.err import OperationalError
    except ImportError:
        return False
    return isinstance(exc, OperationalError) and exc.args[0] in (1205, 1213)


def _connect(*, select_database: bool = True):
    try:
        import pymysql
        from pymysql.cursors import DictCursor
    except ImportError as exc:  # pragma: no cover - 依赖缺失时给出明确提示
        raise RuntimeError(
            "缺少 pymysql，请先 `pip install -r requirements.txt`"
        ) from exc

    db = config.load_config().db
    return pymysql.connect(
        host=db.host,
        port=db.port,
        user=db.user,
        password=db.password,
        database=db.name if select_database else None,
        charset="utf8mb4",
        cursorclass=DictCursor,
        autocommit=False,
        connect_timeout=8,
        read_timeout=10,
        write_timeout=10,
    )


@contextlib.contextmanager
def connection(*, select_database: bool = True) -> Iterator:
    """One transaction; nested independent commits in the same context are forbidden."""
    if _active_connection.get():
        raise RuntimeError("nested database transaction; use the current unit of work")
    cfg = config.load_config().db
    # Configuration/connector identity prevents leases crossing database changes.
    key = (cfg, _connect)
    con = (_pool.acquire(key, lambda: _connect(select_database=True)) if select_database
           else _connect(select_database=False))
    token = _active_connection.set(True)
    healthy = False
    try:
        yield con
        con.commit()
        healthy = True
    except BaseException:
        try:
            con.rollback()
        except Exception:
            pass  # Preserve the original error; never replay a lost COMMIT.
        raise
    finally:
        try:
            if select_database and healthy:
                try:
                    con.rollback()  # End any residual transaction before reuse.
                    con.autocommit(False)
                    con.select_db(cfg.name)  # A caller may have used USE.
                except Exception:
                    _pool.discard(con)
                else:
                    _pool.release(key, con)
            elif select_database:
                _pool.discard(con)
            else:
                con.close()
        finally:
            _active_connection.reset(token)


def init_schema(schema_path: str | None = None) -> None:
    """按 ONI_DB_NAME 建库，再执行只包含表定义的 db/schema.sql。

    初始化连接不预选数据库，因此首次运行时目标库可以尚不存在。
    MySQL DDL 会隐式提交；失败后可以重跑 IF NOT EXISTS 语句，不保证 DDL 回滚。
    """
    import os

    if schema_path is None:
        schema_path = os.path.join(paths.ROOT_DIR, "db", "schema.sql")
    with open(schema_path, encoding="utf-8") as fh:
        sql = fh.read()

    # pymysql 默认不支持一次执行多语句；按分号切分并逐条执行。
    statements = [s.strip() for s in sql.split(";") if s.strip()]
    # 数据库名属于 SQL 标识符，不能使用值参数占位符；转义其中的反引号。
    database = "`" + config.load_config().db.name.replace("`", "``") + "`"
    with connection(select_database=False) as con:
        with con.cursor() as cur:
            cur.execute(
                f"CREATE DATABASE IF NOT EXISTS {database} "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
            )
            cur.execute(f"USE {database}")
            for stmt in statements:
                cur.execute(stmt)
