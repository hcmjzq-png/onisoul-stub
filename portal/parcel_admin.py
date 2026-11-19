"""Local portal adapter for the existing trusted inbox issuer."""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import sys
import time
from zlib import crc32


class LocalParcelAdmin:
    @classmethod
    def from_profile(cls):
        profile_path = Path(os.environ["LOCALAPPDATA"]) / "OniSoul/environments/profiles.local.json"
        settings = json.loads(profile_path.read_text(encoding="utf-8-sig"))
        repo = Path(settings["repo"]).resolve()
        for name in ("app", "tools.game_environments", "tools.issue_parcel"):
            module = sys.modules.get(name)
            if module and not Path(module.__file__).resolve().is_relative_to(repo):
                raise RuntimeError("游戏模块须从当前本地测试服务端加载")
        sys.path.insert(0, str(repo))
        from tools.game_environments import Environments

        manager = Environments(profile_path)
        local = manager.local_env()
        if (local["ONI_DB_HOST"], local["ONI_DB_PORT"], local["ONI_DB_NAME"]) != (
                "127.0.0.1", "3307", "onisoul_local_test"):
            raise RuntimeError("发包面板须使用现有本地测试数据库")
        os.environ.update(local)
        os.environ["STUB_PORT"] = "18081"
        return cls(manager, Path(local["ONI_TABLE_DIR"]), Path(local["ONI_PC_WEB_DIR"]))

    def __init__(self, manager, tables: Path, web: Path):
        from app.business.gameplay import GameplayService
        from app.business.social_inbox_services import SocialInboxServices
        from tools.issue_parcel import reward_entries

        self.manager = manager
        self.validate_target()
        self.inbox = SocialInboxServices(GameplayService())
        self.rewards = {entry["itemId"]: entry for entry in reward_entries(self.inbox)}
        self.icons = {}
        for table in ("item11", "item07"):
            definitions = self.inbox.table(table)
            with (tables / f"{table}Message.json").open(encoding="utf-8-sig") as stream:
                messages = json.load(stream)["message"]
            for item, entry in self.rewards.items():
                if not item.startswith(table + "_"):
                    continue
                row = definitions.get(item, {})
                message = messages.get(row.get("nameId"), {})
                entry["name"] = message.get("cn") or message.get("tw") or (
                    entry["label"] if table == "item11" else item)
                entry.pop("hasIcon")
                icon = row.get("iconName")
                if isinstance(icon, str) and icon:
                    directory = f"{crc32(icon.encode()):08x}"
                    filename = f"{crc32((icon + '_01').encode()):08x}.png"
                    self.icons[item] = web / "client/assets/item" / directory / filename

    def catalog(self) -> list[dict]:
        result = []
        for item, entry in self.rewards.items():
            row = dict(entry)
            path = self.icons.get(item)
            if path is not None and path.is_file():
                row["iconUrl"] = f"/portal-api/admin/parcels/icons/{item}"
            result.append(row)
        return result

    def validate_target(self):
        from tools.game_environments import get_json, validate_health

        validate_health(get_json(18081, timeout=3), "local-test", self.manager.settings["local_instance"])

    @staticmethod
    def players(search: str) -> list[dict]:
        from app import db

        search = search.strip()
        if not search:
            return []
        with db.connection() as con, con.cursor() as cur:
            cur.execute(
                """SELECT player_id AS id, CONVERT(username_key USING utf8mb4) AS name
                   FROM players
                   WHERE username_key IS NOT NULL
                     AND JSON_UNQUOTE(JSON_EXTRACT(state_json, '$.entity.created')) = 'true'
                     AND (LOCATE(%s, username_key) > 0 OR LOCATE(%s, player_id) > 0)
                   ORDER BY username_key = %s DESC, updated_at DESC, player_id
                   LIMIT 15""", (search.encode(), search, search.encode()),
            )
            return list(cur.fetchall())

    def preview(self, player_id: str, items: list[dict]) -> dict:
        from app import state
        from tools.issue_parcel import check_recipient

        rewards = {item["itemId"]: item["quantity"] for item in items}
        if len(rewards) != len(items):
            raise ValueError("包裹内有重复道具，请合并数量")
        if rewards.keys() - self.rewards.keys():
            raise ValueError("包裹包含当前不支持的道具")
        self.inbox.parcel({"createdTime": time.time(), "rewards": rewards})
        name = check_recipient(state.load(player_id), None)
        return {
            "id": secrets.token_urlsafe(24),
            "recipient": {"id": player_id, "name": name},
            "items": [{**self.rewards[item], "quantity": quantity} for item, quantity in rewards.items()],
        }

    def send(self, preview: dict, operator: str) -> dict:
        from app import state
        from tools.issue_parcel import check_recipient

        self.validate_target()
        recipient = preview["recipient"]
        player_id = recipient["id"]
        rewards = {item["itemId"]: item["quantity"] for item in preview["items"]}
        with state.atomic_players((player_id,)) as rows:
            player = rows[player_id]
            check_recipient(player, recipient["name"])
            parcel_id = self.inbox.stage_parcel(
                player, issuance_id=preview["id"], rewards=rewards, created_time=time.time(),
                source={"kind": "administrator", "authority": f"local-portal:{operator}",
                        "reference": "网页管理后台发放"},
            )
            status = "已领取" if parcel_id in self.inbox.ledger(player)["resolved"] else "待领取"
        return {"parcelId": parcel_id, "recipient": recipient, "status": status}
