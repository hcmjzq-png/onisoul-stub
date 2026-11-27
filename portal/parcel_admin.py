"""Portal adapters for the existing trusted inbox issuer."""
from __future__ import annotations

from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import sys
import time
from zlib import crc32


def check_recipient(player: dict, expected_name: str | None = None) -> str:
    entity = player["entity"]
    if not entity.get("created"):
        raise ValueError("找不到已创建的角色")
    name = entity["username"]
    if expected_name is not None and name != expected_name:
        raise ValueError("角色名已变化，请重新核对收件人")
    return name


class ParcelAdmin:
    authority: str

    def __init__(self, tables: Path, web: Path):
        from app.business.gameplay import GameplayService
        from app.business.social_inbox_services import SocialInboxServices

        self.inbox = SocialInboxServices(GameplayService())
        names = {"gold": "金币", "wood": "木材", "food": "粮食", "iron": "铁矿"}
        self.rewards = {item: {"itemId": item, "alias": alias, "label": names[alias]}
                        for item, alias in self.inbox.RESOURCES.items()}
        if hasattr(self.inbox, "potion_items"):
            from app.business.production_inventory import PLAYER_EXP

            self.rewards[PLAYER_EXP] = {"itemId": PLAYER_EXP, "alias": "exp", "label": "经验值"}
            self.rewards.update({item: {"itemId": item, "alias": potion, "label": "消耗品"}
                                 for item, potion in sorted(self.inbox.potion_items().items())})
        self.icons = {}
        for table in dict.fromkeys(item.split("_", 1)[0] for item in self.rewards):
            try:
                definitions = self.inbox.table(table)
            except ValueError:
                # Resource rewards are defined by the Stub even without icon metadata.
                definitions = {}
            try:
                with (tables / f"{table}Message.json").open(encoding="utf-8-sig") as stream:
                    messages = json.load(stream)["message"]
            except FileNotFoundError:
                messages = {}
            for item, entry in self.rewards.items():
                if not item.startswith(table + "_"):
                    continue
                row = definitions.get(item, {})
                message = messages.get(row.get("nameId"), {})
                entry["name"] = message.get("cn") or message.get("tw") or (
                    entry["label"] if table == "item11" else item)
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
        raise NotImplementedError

    def players(self, search: str) -> list[dict]:
        from app import db

        search = search.strip()
        if not search:
            return []
        self.validate_target()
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

        self.validate_target()
        rewards = {item["itemId"]: item["quantity"] for item in items}
        if len(rewards) != len(items):
            raise ValueError("包裹内有重复道具，请合并数量")
        if rewards.keys() - self.rewards.keys():
            raise ValueError("包裹包含当前不支持的道具")
        self.inbox.parcel({"createdTime": time.time(), "rewards": rewards})
        name = check_recipient(state.load(player_id))
        return {
            "id": secrets.token_urlsafe(24),
            "recipient": {"id": player_id, "name": name},
            "items": [{**self.rewards[item], "quantity": quantity} for item, quantity in rewards.items()],
        }

    def send(self, preview: dict, operator: str) -> dict:
        from app import state

        self.validate_target()
        recipient = preview["recipient"]
        player_id = recipient["id"]
        rewards = {item["itemId"]: item["quantity"] for item in preview["items"]}
        with state.atomic_players((player_id,)) as rows:
            player = rows[player_id]
            check_recipient(player, recipient["name"])
            parcel_id = self.inbox.stage_parcel(
                player, issuance_id=preview["id"], rewards=rewards, created_time=time.time(),
                source={"kind": "administrator", "authority": f"{self.authority}:{operator}",
                        "reference": "网页管理后台发放"},
            )
            status = "已领取" if parcel_id in self.inbox.ledger(player)["resolved"] else "待领取"
        return {"parcelId": parcel_id, "recipient": recipient, "status": status}


class LocalParcelAdmin(ParcelAdmin):
    authority = "local-portal"

    @classmethod
    def from_profile(cls):
        manager, local = local_target()
        return cls(manager, Path(local["ONI_TABLE_DIR"]), Path(local["ONI_PC_WEB_DIR"]))

    def __init__(self, manager, tables: Path, web: Path):
        self.manager = manager
        self.validate_target()
        super().__init__(tables, web)

    def validate_target(self):
        validate_local_target(self.manager)


def local_target():
    """Shared fail-closed profile gate for local administrative tools."""
    profile_path = Path(os.environ["LOCALAPPDATA"]) / "OniSoul/environments/profiles.local.json"
    settings = json.loads(profile_path.read_text(encoding="utf-8-sig"))
    repo = Path(settings["repo"]).resolve()
    for name in ("app", "tools.game_environments"):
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
    return manager, local


def validate_local_target(manager):
    from tools.game_environments import get_json, validate_health

    validate_health(get_json(18081, timeout=3), "local-test", manager.settings["local_instance"])


class CloudParcelAdmin(ParcelAdmin):
    authority = "cloud-portal"

    def __init__(self, instance: str):
        from app import config, paths

        db = config.load_config().db
        if (db.host, db.port, db.name) != ("127.0.0.1", 3306, "onisoul_live"):
            raise RuntimeError("云端发包须连接正式服数据库")
        if not db.user or not db.password or db.user == os.getenv("ONI_PORTAL_DB_USER"):
            raise RuntimeError("云端发包需要专用数据库账号")
        self.instance = instance
        super().__init__(Path(paths.TABLE_DIR), Path(paths.PC_WEB_DIR))

    def validate_target(self):
        connection = HTTPConnection("127.0.0.1", 18080, timeout=3)
        try:
            connection.request("GET", "/client/status")
            response = connection.getresponse()
            if response.status != 200:
                raise RuntimeError("正式服状态不可用")
            status = json.loads(response.read(8192))
        finally:
            connection.close()
        if (status.get("service"), status.get("status"), status.get("environment"),
                status.get("instance_id")) != ("onisoul-stub", "up", "cloud", self.instance):
            raise RuntimeError("正式服实例身份不匹配")
