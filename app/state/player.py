"""玩家状态存取。

存储模型：players 表每行一个 player_id，整份嵌套状态序列化为 state_json。
业务层拿到的仍是 dict；持久层只负责整行读 / 整行写，不把状态拆成关系表。

TODO(待从客户端 bundle 核对)：初始状态业务字段目前只给最小占位；bundle 未核对前
不编造键名与初始数值。
"""
from __future__ import annotations

import json
import time
from typing import Any

from app import db

DEFAULT_PLAYER_ID = "1"
COUNTRY_ID_PATTERN = r"country[0-9]{2}"


class StateConflictError(RuntimeError):
    """The caller attempted to save a stale player snapshot."""


class RetryableTransactionError(StateConflictError):
    """The entire transaction rolled back; reload and retry the operation."""


def revision(state: dict[str, Any]) -> int:
    value = state.get("_revision", 0)
    if type(value) is not int or value < 0:
        raise ValueError("invalid persisted state revision")
    return value


def decode_state(raw: Any, player_id: str) -> dict[str, Any]:
    try:
        data = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
    except (ValueError, TypeError) as exc:
        raise ValueError("invalid persisted player state") from exc
    if not isinstance(data, dict) or not isinstance(data.get("entity", {}), dict):
        raise ValueError("invalid persisted player state")
    data.setdefault("entity", {})["playerId"] = player_id
    data["_revision"] = revision(data)
    return data


def _default_state(player_id: str) -> dict[str, Any]:
    return {
        "version": 1,
        "_revision": 0,
        "entity": {
            "playerId": str(player_id or DEFAULT_PLAYER_ID),
            "created": False,
            "username": "",
            "country": "",
            "level": 1,
        },
        # TODO: 初始业务字段（行动点、资源、武将、建筑、任务、编成等）待从客户端
        #       bundle 核对后补齐；未核对前不加键、不写初始数值。
    }


def load(player_id: str = DEFAULT_PLAYER_ID) -> dict[str, Any]:
    """Only absent players receive defaults; corrupt saves must never be overwritten."""
    pid = str(player_id or DEFAULT_PLAYER_ID)
    with db.connection() as con:
        with con.cursor() as cur:
            cur.execute(
                "SELECT state_json FROM players WHERE player_id = %s", (pid,)
            )
            row = cur.fetchone()
    if not row:
        return _default_state(pid)
    return decode_state(row["state_json"], pid)


def read_version(player_id: str) -> tuple[int, Any] | None:
    """Small durable probe; no JSON transfer/decode and no cached authorization.

    updated_at also detects supported maintenance replacements of a save. The
    JSON revision remains authoritative for ordinary CAS and multi-player writes.
    """
    with db.connection() as con, con.cursor() as cur:
        cur.execute("SELECT JSON_EXTRACT(state_json, '$._revision') AS revision, updated_at "
                    "FROM players WHERE player_id = %s", (player_id,))
        row = cur.fetchone()
    if row is None:
        return None
    raw = row["revision"]
    value = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
    return revision({"_revision": 0 if raw is None else value}), row["updated_at"]


def player_ids() -> tuple[str, ...]:
    """Discover persisted opponents; callers recheck eligibility under row locks."""
    with db.connection() as con, con.cursor() as cur:
        cur.execute("SELECT player_id FROM players ORDER BY player_id LIMIT 128")
        return tuple(row["player_id"] for row in cur.fetchall())


def player_ids_by_name(names: tuple[str, ...]) -> dict[str, str]:
    """Resolve exact display names through the existing binary unique index."""
    if not names:
        return {}
    parameters = tuple(name.encode("utf-8") for name in names)
    markers = ", ".join(["%s"] * len(parameters))
    with db.connection() as con, con.cursor() as cur:
        cur.execute("SELECT username_key, player_id FROM players WHERE username_key IN (" + markers + ")", parameters)
        return {bytes(row["username_key"]).decode("utf-8"): row["player_id"] for row in cur.fetchall()}


def search_player_rows(actor: str, *, name: str | None, exact: bool, country: str,
                       levels: tuple[int, int], habit: str, limit: int, offset: int) -> list[dict]:
    """Read one directory page from the player store, in binary display-name order."""
    created = "JSON_EXTRACT(state_json, '$.entity.created')"
    saved_country = "JSON_UNQUOTE(JSON_EXTRACT(state_json, '$.entity.country'))"
    level = "JSON_EXTRACT(state_json, '$.entity.level')"
    clauses = ["player_id <> %s", "TRIM(player_id) <> ''", "username_key IS NOT NULL",
               f"JSON_TYPE({created}) = 'BOOLEAN'",
               f"JSON_UNQUOTE({created}) = 'true'",
               "REGEXP_LIKE(CONVERT(username_key USING utf8mb4), '[^[:space:][:cntrl:]]')",
               "JSON_TYPE(JSON_EXTRACT(state_json, '$.entity.username')) = 'STRING'",
               f"REGEXP_LIKE({saved_country}, %s, 'c')",
               f"JSON_TYPE({level}) IN ('INTEGER', 'DOUBLE', 'DECIMAL')",
               f"CAST(JSON_UNQUOTE({level}) AS DECIMAL(20,4)) BETWEEN %s AND %s"]
    values: list[str | int] = [actor, f"^{COUNTRY_ID_PATTERN}$", *levels]
    if name is not None:
        prefix = name.encode("utf-8")
        if exact:
            clauses.append("username_key = UNHEX(%s)")
            values.append(prefix.hex())
        else:
            # Valid UTF-8 cannot contain 0xff. The indexed range matches a
            # literal prefix, including names that contain SQL wildcards.
            clauses.append("username_key >= UNHEX(%s) AND username_key < UNHEX(%s)")
            values.extend((prefix.hex(), (prefix + b"\xff").hex()))
    if country:
        clauses.append(f"CAST({saved_country} AS BINARY) = %s")
        values.append(country)
    if habit:
        clauses.append("JSON_SEARCH(JSON_EXTRACT(state_json, '$.selfIntroduction.habits'), 'one', %s) IS NOT NULL")
        values.append(habit)
    with db.connection() as con, con.cursor() as cur:
        cur.execute("SELECT player_id, state_json FROM players WHERE " + " AND ".join(clauses)
                    + " ORDER BY username_key, player_id LIMIT %s OFFSET %s", (*values, limit, offset))
        return [decode_state(row["state_json"], row["player_id"]) for row in cur.fetchall()]


def save(state: dict[str, Any], player_id: str = DEFAULT_PLAYER_ID) -> None:
    """Save a player snapshot using optimistic revision checking."""
    pid = str(player_id or DEFAULT_PLAYER_ID)
    now = time.time()
    expected_revision = revision(state)
    with db.connection() as con:
        with con.cursor() as cur:
            cur.execute(
                "SELECT state_json FROM players WHERE player_id = %s FOR UPDATE",
                (pid,),
            )
            row = cur.fetchone()
            current_revision = 0
            if row:
                current_revision = revision(decode_state(row["state_json"], pid))
            if current_revision != expected_revision:
                raise StateConflictError(
                    f"player {pid} revision changed: "
                    f"expected {expected_revision}, found {current_revision}"
                )

            next_revision = expected_revision + 1
            payload = json.dumps({**state, "_revision": next_revision},
                                 ensure_ascii=False, allow_nan=False)
            if row:
                cur.execute(
                    "UPDATE players SET state_json = %s, updated_at = %s "
                    "WHERE player_id = %s",
                    (payload, now, pid),
                )
            else:
                cur.execute(
                    "INSERT INTO players (player_id, state_json, updated_at) "
                    "VALUES (%s, %s, %s)",
                    (pid, payload, now),
                )
    # connection() 正常退出后事务才已提交；任何失败都保留调用方的旧版本号。
    state["_revision"] = next_revision
