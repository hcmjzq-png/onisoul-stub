"""Normal-client stat stones and removal, using existing table-backed rules.

Original requests have no operation ID: identical new uses and resends cannot
be distinguished, so each accepted legacy call remains one use. Explicit
operationId calls use CardGrowthServices.call's bounded, atomic receipts for
both stones and skill pearls. No time bucket suppresses legitimate new clicks.
"""
from __future__ import annotations

from copy import deepcopy
from functools import partial

from app.business.card_growth_services import CardGrowthServices
from app.business.decks import character_wire
from app.business.player_services import integer
from app.business.skill_growth import experience_required

USE = "politic/support_item/useDopingItem"
REMOVE = "politic/support_item/useDopingRemoveItem"
SKILL = "politic/support_item/useSkillPotion"


class CharacterItems(CardGrowthServices):
    # Protected/assigned cards remain owned; these actions consume items only.
    # The original preview keeps the item button enabled on ordinary cards.
    allow_assigned_doping = True

    def register(self, registry) -> None:
        for api, handler in ((USE, self.use_doping), (REMOVE, self.remove_doping), (SKILL, self.use_skill)):
            registry.register(api, self.service._guard(api, partial(self.call, api, handler)))

    def row(self, name: str, key: str) -> dict:
        if not isinstance(key, str) or not key:
            raise ValueError("请选择有效的道具或技能。")
        row = self.table(name).get(key)
        if not isinstance(row, dict):
            raise ValueError(f"no stub response: missing {name} row {key}")
        return row

    def use_skill(self, player: dict, params: dict) -> dict:
        if set(params) - {"token", "potionId", "characterId", "count", "slot"}:
            raise ValueError("技能宝珠请求包含未知字段。")
        _, target = self.doping_target(player, {k: v for k, v in params.items() if k != "slot"}, remove=False)
        raw_slot = params.get("slot")
        if isinstance(raw_slot, str) and raw_slot in ("1", "2", "3"):
            raw_slot = int(raw_slot)
        slot = str(integer(raw_slot, 1, 3) - 1)  # Original wrapper is one-based.
        selected = (target.get("skills") or {}).get(slot)
        if (not isinstance(selected, dict) or selected.get("id") in (None, "", "empty", "none")
                or integer(selected.get("learning"), 1, 10) > integer(target.get("grade"), 1, 10)):
            raise ValueError("请选择已经习得的技能槽。")
        potion = self.row("potion", params.get("potionId"))
        if (potion.get("category") != "skill" or potion.get("uses") != ["skill"]
                or not isinstance(potion.get("effects"), list) or len(potion["effects"]) != 1
                or not isinstance(potion.get("itemID"), str)):
            raise ValueError("请选择技能宝珠。")
        # ConflateItem offers 1/10/50/100/500 and the actual inventory count
        # for "use all". That last button can send any positive integer.
        count = integer(params.get("count"), 1)
        items = player.get("items")
        if not isinstance(items, dict):
            raise ValueError("no stub response: invalid item inventory")
        left = integer(items.get(potion["itemID"], 0)) - count
        if left < 0:
            raise ValueError("技能宝珠数量不足。")
        code = selected["id"]
        level, remaining = integer(selected.get("level"), 1), integer(selected.get("exp"))
        definition = self.row("skill", code)
        if level >= integer(definition.get("changeLevel"), 1) and definition.get("changeId") == "none":
            raise ValueError("该技能已达最高等级。")
        gained = integer(integer(potion["effects"][0], 1) * count, 1)
        remaining = integer(remaining + gained)
        seen = {code}
        for _ in range(1024):
            cap = integer(definition.get("changeLevel"), 1)
            if level > cap:
                raise ValueError("no stub response: invalid saved skill level")
            if level == cap:
                change = definition.get("changeId")
                if change == "none":
                    remaining = 0
                    break
                if not isinstance(change, str) or change in seen:
                    raise ValueError("no stub response: invalid skill evolution chain")
                seen.add(change)
                definition = self.row("skill", change)
                code, level = change, 1
                # Next-stage ID/cap come from the original table. Reset to 1
                # and carry excess EXP are explicit local settlement policies.
                continue
            growth = self.row("skillLevel", str(level + 1))
            need = experience_required(growth, definition)
            if remaining < need:
                break
            remaining -= need
            level += 1
        else:
            raise ValueError("no stub response: skill growth exceeds supported chain")
        changed = deepcopy(target)
        changed["skills"][slot].update(id=code, level=float(level), exp=float(remaining))
        items[potion["itemID"]] = left
        target.update(changed)
        return {"potion": {params["potionId"]: {"amount": float(left)}},
                "character": character_wire(target), "addPoint": float(gained)}
