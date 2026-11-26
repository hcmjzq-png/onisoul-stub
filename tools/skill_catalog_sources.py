"""Historical acquisition evidence matched to the PC skill and prize tables."""

from collections import defaultdict


PACK_ARTICLE = "https://www.famitsu.com/news/201302/14028676.html"
FIRST_PACK_ARTICLE = "https://www.4gamer.net/games/150/G015000/20121220010/"
SOUL_NOTICE = "https://forum.gamer.com.tw/C.php?bsn=22241&gothis=63735&page=4&snA=1530"
YELLOW_NOTICE = "https://www.famitsu.com/news/201308/08038095.html"
CASTLE_NOTICE = "https://www.gamersky.com/news/201311/308463.shtml"
SOUL_NAMES = {
    "purple": "紫魂", "red": "赤魂", "green": "绿魂", "blue": "青魂",
    "yellow": "黄魂", "black": "黑魂", "white": "白魂",
}
LOTTERY_PRIZES = {
    "lottery_oni", "lottery_turf_war", "lottery_green", "lottery_blue",
    "lottery_yellow", "lottery_black", "lottery_white",
}
PACK_TABLES = {
    series: tuple(f"booster_hyakkaryoran_{series}_{suffix}.json" for suffix in ("pack", "pack2", "packa", "packb", "packc"))
    for series in ("001", "003")
}
SOURCE_TABLES = {
    "item01.json", "item01Message.json", "character.json", "lottery.json",
    *(table for tables in PACK_TABLES.values() for table in tables),
    "quest_3_0099_reward.json", "reward04_mypage.json",
    *(name + ".json" for name in LOTTERY_PRIZES),
}

# These names and effects were cross-checked against the announcement and the PC
# skill text. Omit same-name rows whose effects do not distinguish their IDs.
PACK_SKILLS = {
    "03436": ("笃敬信心【壹】", "00688"),
    "03493": ("比翼乃二刀【壹】", "01386"),
    "06226": ("平稳春日【壹】", "01487"),
    "06244": ("军神乃母【壹】", "01376"),
    "06249": ("勇猛丸十字【壹】", "01366"),
    "06254": ("八咫小乌【壹】", "00867"),
    "06259": ("黄金乃磔柱【壹】", "00062"),
    "07030": ("武功演出术【壹】", "00610"),
    "07040": ("连装种子岛【壹】", "01372"),
    "08235": ("烂熟过日【壹】", "01328"),
    "08245": ("纯心悬想【壹】", "01525"),
    "08250": ("鲜美透凉【壹】", "01368"),
    "08281": ("红六连钱【壹】", "01342"),
    "08286": ("锦上添花【壹】", "01298"),
    "09225": ("王道乃海图【壹】", "01301"),
    "09230": ("讨魔乃白头巾【壹】", "01354"),
}
SOUL_SKILLS = {
    "03689": ("饭富赤备", "赤魂", "饭富虎昌", None),
    "06508": ("鸣子乃计", "白魂", "吉冈妙林尼", 2),
    "08621": ("咲勇乃茶事", "青魂", "古田织部", 2),
    "15219": ("瑞光天照", "赤魂", "瑞溪院", 4),
    "15220": ("斗枯", "黑魂", "大内贞子", 6),
    "15221": ("夜天光", "紫魂", "松下凛", 6),
    "15222": ("才人选", "绿魂", "冈本显逸", 6),
}
CASTLE_SKILLS = {
    "03910": ("幻磷华凛", 2), "03911": ("心樱绯丽", 2),
    "09329": ("樱华雄姿", 4), "09332": ("华丽奔放", 4),
}
YELLOW_CANDIDATES = {
    "03800": ("雷光一闪", "03908"), "03908": ("雷光一闪", "03800"),
    "03907": ("协助一闪【极】", "13025"), "13025": ("协助一闪【极】", "03907"),
}


def collect_lottery_pools(tables):
    items = tables.get("item01.json", {})
    pools = {}
    for row in tables.get("lottery.json", {}).values():
        label = SOUL_NAMES.get(row["costType"])
        table = row["prize"] + ".json"
        if label and table in tables:
            pools[label] = {
                "table": table,
                "items": sorted(key for key, prize in tables[table].items() if key in items and prize["weight"] > 0),
            }
    return pools


def collect_sources(tables):
    sources = defaultdict(list)
    skills = tables["skill.json"]
    messages = tables["skillMessage.json"]
    items = tables.get("item01.json", {})
    item_messages = tables.get("item01Message.json", {})
    pools = collect_lottery_pools(tables)

    def add(code, name, kind, label, proof, url, **extra):
        key = f"skill1_{code}_01"
        if messages.get(skills.get(key, {}).get("name"), {}).get("tw") == name:
            sources[key].append({"kind": kind, "label": label, "proof": proof, "url": url, **extra})

    def add_pack(code, name, number, series, title, date, url):
        item_id = f"item01_{number}01"
        card_id = f"chara1_{number}_01"
        pack_table = next((table for table in PACK_TABLES[series] if item_id in tables.get(table, {})), None)
        item = items.get(item_id, {})
        card_name = item_messages.get(item.get("nameId"), {}).get("tw")
        if not pack_table or not card_name or item.get("parameterId") != card_id:
            return
        if card_id not in tables.get("character.json", {}):
            return
        add(code, name, "pack", title, f"{pack_table} → {item_id} → {card_id}。日服 {date} 公告列出该卡的技能名和效果。",
            url, card=card_name, cardPools=[label for label, pool in pools.items() if item_id in pool["items"]])

    add_pack("06163", "尼御台【壹】", "00482", "001", "百花缭乱‧壹", "2012-12-20", FIRST_PACK_ARTICLE)
    for code, (name, number) in PACK_SKILLS.items():
        add_pack(code, name, number, "003", "百花缭乱‧参", "2013-02-14", PACK_ARTICLE)

    for code in ("06226", "08250"):
        name, number = PACK_SKILLS[code]
        item_id = f"item01_{number}01"
        card_name = item_messages.get(items.get(item_id, {}).get("nameId"), {}).get("tw")
        if not card_name:
            continue
        proof = "日服 2013-02-14 公告将该卡列为活动通关奖励，并在卡片介绍中列出该技。"
        reward = tables.get("quest_3_0099_reward.json", {}).get("quest_3_0099_09_001", {})
        if item_id in reward.values():
            proof += f" PC 原奖励表 quest_3_0099_reward.json · quest_3_0099_09_001 也列出 {item_id}。"
        add(code, name, "event", "婚礼百花缭乱绘卷", proof, PACK_ARTICLE, card=card_name)

    exchange_id = "item01_0177401"
    event_table = "reward04_mypage.json"
    reward_key = "reward04_01_05133_1"
    exchange = tables.get(event_table, {}).get(reward_key, {})
    if exchange_id in exchange.values() and items.get(exchange_id, {}).get("parameterId") == "chara1_01774_01":
        for code, (name, grade) in CASTLE_SKILLS.items():
            add(code, name, "event", "幻梦清洲城 · 闪雷枪家宝兑换",
                f"{event_table} · {reward_key} → {exchange_id}。台服 2013-11 公告列出技能效果、解锁槽及 3,000 个家宝兑换条件。",
                CASTLE_NOTICE, card="小泷御前", grade=grade)

    add("08596", "天魔波旬剑", "event", "鬼友邀请特典", "日服公告转载把该技列为织田信长 梦的鬼友邀请特典。",
        SOUL_NOTICE, card="织田信长 梦")

    for code, (name, soul, card, grade) in SOUL_SKILLS.items():
        add(code, name, "soul", soul + "鬼签", "日服公告转载列出鬼签、武将和该技能。历史公告所列产出适用当期奖池。",
            SOUL_NOTICE, card=card, soul=soul, grade=grade)

    for code, (name, alternate) in YELLOW_CANDIDATES.items():
        add(code, name, "soul", "黄魂鬼签候选",
            "日服 2013-08 公告列出该技能名，但 PC 原表存在同名同效果的记录，具体掉落 ID 待验证。",
            YELLOW_NOTICE, card="技能继承祭品【元气】", soul="黄魂", candidate=f"skill1_{alternate}_01")
    return sources, pools
