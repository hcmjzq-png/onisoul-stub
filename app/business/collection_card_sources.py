"""Exact PC jewel redemption rows with a matching historical skill scope."""
from dataclasses import dataclass

from app.business.card_issuance import CardIssuance
from app.business.character_unique_skills import CATALOG_CHANNELS, catalog_reference


@dataclass(frozen=True)
class JewelCardSource:
    issuance: CardIssuance
    card_ids: tuple[str, ...]
    repeat: bool = True
    need_amount: int = 5


def _source(region: str, kind: str, scope: str, date: str, *card_ids: str,
            repeat: bool = True, need_amount: int = 5) -> JewelCardSource:
    return JewelCardSource(CardIssuance(CATALOG_CHANNELS[kind], catalog_reference(region, kind, scope, date)),
                           card_ids, repeat, need_amount)


JEWEL_CARD_SOURCES = {
    "series08_01016": _source("TW", "raid_relic", "台服2014-04-22｜恶鬼罗刹家宝", "2014-04-22", "chara1_01625_01"),
    "series08_05112": _source("TW", "raid_relic", "台服恶鬼家宝｜2013-09-03", "2013-09-03", "chara1_01558_01"),
    "series08_01023": _source("JP", "raid_relic", "日服卡普空合作恶鬼｜FC2 技能实录", "2014-04-23", "chara1_01813_01"),
    "series08_01024": _source("TW", "raid_relic", "台服卡普空合作恶鬼家宝｜2013-10-08", "2013-10-08", "chara1_01488_01"),
    "series08_04006": _source("TW", "raid_relic", "台服卡普空合作恶鬼家宝｜2013-10-08", "2013-10-08", "chara1_01335_01"),
    "series08_05126": _source("TW", "raid_relic", "台服恶鬼罗刹家宝｜2013-12-10", "2013-12-10",
                              "chara1_01698_01", "chara1_01699_01", "chara1_01700_01"),
    "series08_05087": _source("JP", "raid_relic", "日服鹿岛神宫参拜·觉书家宝", "2014-01-09", "chara1_01718_01"),
    "series08_05054": _source("JP", "raid_relic", "日服圣诞活动·加百列笼手家宝", "2013-12-12",
                              "chara1_01895_01", "chara1_01896_01", "chara1_01897_01"),
    "series08_04008": _source("TW", "event_relic_exchange", "台服鬼武者贰｜火绳枪后续兑换", "2013-07-30", "chara1_00868_01"),
    "series08_05133": _source("TW", "dream_relic_exchange", "台服清洲城／闪雷枪×3000", "2013-11-19",
                              "chara1_01774_01", repeat=False, need_amount=3000),
}


def jewel_card_source(series: str, row: dict, reward_id: str, rewards: dict[str, int],
                      items: dict) -> CardIssuance | None:
    entry = JEWEL_CARD_SOURCES[series]
    number = series.removeprefix("series08_")
    first = f"reward04_01_{number}_1"
    if reward_id != first and (not entry.repeat or reward_id != first[:-1] + "2"):
        return None
    if row["needAmount"] != entry.need_amount or any(
            not isinstance(code, str) or not code.startswith("item08_" + number) for code in row["items"]):
        return None
    # Each audited row draws one card. A mixed card batch has no single proven
    # source, so do not apply this scope to the whole parcel.
    card_items = [code for code in rewards if code.startswith("item01_")]
    if len(card_items) != 1:
        return None
    code = card_items[0]
    item = items.get(code, {})
    card = item.get("parameterId")
    if (item.get("enable") is True and item.get("category") == "character" and card in entry.card_ids
            and code == "item01_" + card.removeprefix("chara1_").replace("_", "")):
        return entry.issuance
    return None
