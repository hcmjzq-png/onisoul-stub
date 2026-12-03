"""PC skill coins/slot refresh: DeckConflate_SkillRefresh.cs:250-269,526-543.

bundle fields: characterIds/skillCoins and result.{character,category,amount};
payment IDs/prices/categories and per-pool rate/rate_credit are installed tables.
Compatibility: repeatable refresh requires operationId from PrepareMutation;
unrebuilt clients retain their ordinary material-based growth operations, but
this formerly blocked route returns a recoverable refusal without charging.
SERVER POLICY (待验证): each donor yields character.materialPoint plus its
characterLevel.materialPoint coins (no faction/EXP-success bonus). No recovered
original coin conversion table exists. Refresh resets one G2/G4/G6 slot to L1,
preserves its learning gate, and samples the original weighted pool including
the current skill. Inheritance restrictions are NOT refresh restrictions.
"""
from __future__ import annotations

from copy import deepcopy
from functools import partial
from secrets import randbelow

from app.business import character_collection
from app.business.character_powerup import CharacterPowerUp
from app.business.decks import CHARACTER_DEBUG_HIGH_WATER, character_id, character_wire
from app.business.player_services import integer

COINS_API = "deck/setSkillcoins"
REFRESH_API = "deck/setSkillSlot"
PAYMENTS = {f"slot_{category:04d}_{slot}": (grade, "card" if category == 1 else "credit")
            for category in (1, 2) for slot, grade in enumerate((2, 4, 6), 1)}
SLOTS = {2: "0", 4: "1", 6: "2"}


class SkillRefresh(CharacterPowerUp):
    def register(self, registry):
        for api, action in ((COINS_API, self.coins), (REFRESH_API, self.refresh)):
            registry.register(api, self.service._guard(api, partial(self.call, api, action)))

    def coins(self, player: dict, params: dict) -> dict:
        self.require_player(player)
        if set(params) - {"token", "characterIds", "operationId"}:
            raise ValueError("技能币兑换请求包含未知字段。")
        ids = self.ids(params.get("characterIds"))
        if len(ids) > 8:
            raise ValueError("一次最多炼化八张武将。")
        owned, stored = player.get("characters") or {}, player.get("storedCharacters") or {}
        if owned.keys() & stored.keys():
            raise ValueError("武将实例身份重复，请先修复存档。")
        blocked = self.references(player, "characters") | set(
            (player.get("protectedCards") or {}).get("characters") or [])
        if any(key not in owned or key in blocked for key in ids):
            raise ValueError("武将不存在、已消耗，或处于保护、头像、编队中。")
        gained = 0
        for key in ids:
            source, grade, level, _ = self.card(owned[key])
            code = integer(source.get("characterCode"))
            if code in (60000, 60001) or 65536 - code < 10:
                raise ValueError("特殊素材武将的技能币兑换规则尚未验证。")
            gained += integer(source.get("materialPoint")) + integer(
                self.row("characterLevel", f"{grade}_{level}").get("materialPoint"))
        if gained <= 0:
            raise ValueError("所选武将没有可兑换的技能币。")
        balance = integer(integer(player.get("skillCoins", 0)) + gained)
        high = max(integer(player.get(CHARACTER_DEBUG_HIGH_WATER, 0)),
                   *(int(character_id(key)) for key in owned.keys() | stored.keys()))
        character_collection.record(player, (owned[key] for key in ids))
        for key in ids:
            del owned[key]
        player["skillCoins"], player[CHARACTER_DEBUG_HIGH_WATER] = balance, high
        player.setdefault("counters", {})["characterCount"] = len(owned)
        return {"characterIds": {str(i): float(key) for i, key in enumerate(ids)},
                "skillCoins": float(balance)}

    def refresh(self, player: dict, params: dict) -> dict:
        self.require_player(player)
        self.require_identity(params)
        if set(params) - {"token", "baseId", "paymentId", "operationId"}:
            raise ValueError("技能刷新请求包含未知字段。")
        key = character_id(params.get("baseId"))
        owned, stored = player.get("characters") or {}, player.get("storedCharacters") or {}
        if owned.keys() & stored.keys() or key not in owned:
            raise ValueError("刷新主卡不在武将栏中，请刷新。")
        payment_id = params.get("paymentId")
        if not isinstance(payment_id, str) or payment_id not in PAYMENTS:
            raise ValueError("该技能刷新槽位或付费方式尚未验证。")
        threshold, category = PAYMENTS[payment_id]
        payment = self.row("skill_slot_payment", payment_id)
        if payment.get("id") != payment_id or payment.get("category") != category:
            raise ValueError("技能刷新付费表关联无效。")
        cost = integer(payment.get("amount"), 1)
        card = owned[key]
        source, grade, _, _ = self.card(card)
        code = integer(source.get("characterCode"))
        if code in (60000, 60001) or 65536 - code < 10 or grade < threshold:
            raise ValueError("主卡尚未解锁该刷新技能槽。")
        skills = card.get("skills", {})
        if (not isinstance(skills, dict)
                or any(not isinstance(skill, dict) for skill in skills.values())):
            raise ValueError("武将技能槽存档无效。")
        matching = [slot for slot, skill in skills.items() if skill.get("learning") == threshold]
        if len(matching) > 1:
            raise ValueError("多个技能占用相同习得品阶，未扣费。")
        slot = matching[0] if matching else SLOTS[threshold]
        if slot not in ("0", "1", "2"):
            raise ValueError("该历史技能槽布局不支持刷新，未扣费。")
        previous = skills.get(slot, {})
        if previous and previous.get("learning") != threshold:
            raise ValueError("该技能槽已被其他习得品阶占用，未扣费。")
        balance = integer(player.get("skillCoins", 0) if category == "card"
                          else player["resources"]["credit"].get("amount"))
        if balance < cost:
            raise ValueError("技能币或点券不足，未刷新技能。")
        weight_field = "rate" if category == "card" else "rate_credit"
        pool = self.table(f"skillRefreshG{threshold}")
        candidates = []
        total = 0
        for skill_id, row in sorted(pool.items()):
            definition = self.row("skill", skill_id)
            if row.get("id") != skill_id or definition.get("type") not in ("battle", "politic"):
                raise ValueError("技能刷新池引用无效，未扣费。")
            weight = integer(row.get(weight_field))
            if weight:
                total = integer(total + weight, 1)
                candidates.append((skill_id, weight))
        if not total:
            raise ValueError("技能刷新池没有合法候选，未扣费。")
        ticket = integer(randbelow(total), 0, total - 1)
        selected = None
        for skill_id, weight in candidates:
            if ticket < weight:
                selected = skill_id
                break
            ticket -= weight
        updated = deepcopy(card)
        updated["skills"] = deepcopy(skills)
        updated["skills"][slot] = {
            "id": selected, "learning": float(threshold), "level": 1.0, "exp": 0.0, "visible": True}
        remaining = balance - cost
        owned[key] = updated
        if category == "card":
            player["skillCoins"] = remaining
        else:
            player["resources"]["credit"]["amount"] = remaining
        return {"result": {"character": character_wire(updated), "category": category,
                           "amount": float(remaining)}}
