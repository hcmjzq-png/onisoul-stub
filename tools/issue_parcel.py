"""Issue a parcel to a character on the existing local test server."""
from __future__ import annotations

import argparse
import getpass
import json
import os
from pathlib import Path
import re
import sys
import time
from zlib import crc32

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.game_environments import Environments, get_json, validate_health


def reward_entries(service):
    from app import paths
    from app.business.production_inventory import PLAYER_EXP

    names = {"gold": "金币", "wood": "木材", "food": "粮食", "iron": "铁矿"}
    entries = [
        {"alias": alias, "itemId": item, "label": names[alias]}
        for item, alias in service.RESOURCES.items()
    ]
    entries.append({"alias": "exp", "itemId": PLAYER_EXP, "label": "经验值"})
    entries.extend(
        {"alias": potion, "itemId": item, "label": "消耗品"}
        for item, potion in sorted(service.potion_items().items())
    )
    definitions = {**service.table("item11"), **service.table("item07")}
    icon_root = Path(paths.PC_WEB_DIR) / "client" / "assets" / "item"
    for entry in entries:
        icon = definitions.get(entry["itemId"], {}).get("iconName")
        if not isinstance(icon, str) or not icon:
            entry["hasIcon"] = False
            continue
        directory = f"{crc32(icon.encode('utf-8')):08x}"
        filename = f"{crc32((icon + '_01').encode('utf-8')):08x}.png"
        entry["hasIcon"] = (icon_root / directory / filename).is_file()
    return entries


def parse_items(items, aliases):
    from app.business.player_services import integer

    rewards = {}
    for spec in items:
        name, separator, amount = spec.partition("=")
        if not separator or not re.fullmatch(r"[0-9]+", amount):
            raise ValueError(f"奖励请填写为 ID=正整数：{spec}")
        item = aliases.get(name, name)
        if item in rewards:
            raise ValueError(f"同一个道具只能填写一次：{item}")
        rewards[item] = integer(int(amount), 1)
    return rewards


def send_or_preview(args, service):
    from app import db, state
    from app.business.card_issuance import CARD_ISSUANCE, GENERIC_ISSUANCE, CardChannel, CardIssuance
    from app.business.character_material_rewards import MATERIAL_REWARD_ITEMS
    from app.business.production_inventory import PLAYER_EXP

    aliases = {alias: item for item, alias in service.RESOURCES.items()}
    aliases["exp"] = PLAYER_EXP
    if any(spec.startswith("potion") for spec in args.item):
        aliases.update({potion: item for item, potion in service.potion_items().items()})
    rewards = parse_items(args.item, aliases)
    now = time.time()
    issuance = GENERIC_ISSUANCE
    if args.material_review:
        if len(rewards) != 1 or not rewards.keys() <= MATERIAL_REWARD_ITEMS.keys():
            raise ValueError("材料卡验收发放每次只能指定一种已核验材料卡")
        issuance = CardIssuance(CardChannel.MATERIAL_REVIEW, next(iter(rewards)))
    service.parcel({"createdTime": now, "rewards": rewards, CARD_ISSUANCE: issuance.record()})

    if args.player is not None:
        with db.connection() as con, con.cursor() as cur:
            cur.execute("SELECT player_id FROM players WHERE username_key = %s",
                        (args.player.encode("utf-8"),))
            match = cur.fetchone()
        if match is None:
            raise ValueError(f"找不到角色「{args.player}」")
        player_id = match["player_id"]
    else:
        player_id = args.player_id

    if args.send:
        with state.atomic_players((player_id,)) as rows:
            player = rows[player_id]
            name = check_recipient(player, args.player)
            parcel = service.stage_parcel(
                player, issuance_id=args.issuance_id, rewards=rewards, created_time=now,
                source={"kind": "administrator", "authority": getpass.getuser(),
                        "reference": args.reason},
                card_issuance=issuance,
            )
            status = "已领取" if parcel in service.ledger(player)["resolved"] else "待领取"
        return {"status": status, "player": name, "playerId": player_id,
                "issuanceId": args.issuance_id, "parcelId": parcel, "rewards": rewards}

    name = check_recipient(state.load(player_id), args.player)
    return {"status": "预览", "player": name, "playerId": player_id, "rewards": rewards}


def check_recipient(player, expected_name):
    entity = player["entity"]
    if not entity.get("created"):
        raise ValueError("找不到已创建的角色")
    name = entity["username"]
    if expected_name is not None and name != expected_name:
        raise ValueError("角色名已变化，请重新核对收件人")
    return name


def main(argv=None):
    parser = argparse.ArgumentParser(description="在现有本地测试服发放收件箱包裹。")
    parser.add_argument("--list-rewards", action="store_true", help="列出可发放的奖励")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--player", help="收件人的完整角色名")
    target.add_argument("--player-id", help="收件人的 player_id")
    parser.add_argument("--item", action="append", default=[], metavar="ID=数量",
                        help="添加一项奖励。可指定多次，例如 --item gold=100 --item exp=10")
    parser.add_argument("--send", action="store_true", help="提交发放，省略时预览")
    parser.add_argument("--material-review", action="store_true", help="使用已核验材料卡验收白名单")
    parser.add_argument("--issuance-id", help="本次发行编号。重试使用同一个编号")
    parser.add_argument("--reason", default="本地收件箱人工发放", help="发行记录中的原因")
    args = parser.parse_args(argv)
    if args.list_rewards:
        if args.player is not None or args.player_id is not None or args.item or args.send or args.material_review:
            parser.error("--list-rewards 请单独使用")
    elif not (args.player or args.player_id) or not args.item:
        parser.error("请填写 --player 或 --player-id，以及至少一个 --item")
    if args.send and not args.issuance_id:
        parser.error("--send 需要 --issuance-id")

    try:
        profile = Path(os.environ["LOCALAPPDATA"]) / "OniSoul/environments/profiles.local.json"
        manager = Environments(profile)
        if not args.list_rewards:
            validate_health(get_json(18081), "local-test", manager.settings["local_instance"])
        os.environ.update(manager.local_env())

        from app.business.gameplay import GameplayService
        from app.business.social_inbox_services import SocialInboxServices

        service = SocialInboxServices(GameplayService())
        result = reward_entries(service) if args.list_rewards else send_or_preview(args, service)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"发包工具：{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
