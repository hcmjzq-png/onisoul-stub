"""Versioned patrol reward sampling and permanent component issuance.

Named groups choose one weighted candidate; each `none` slot is an independent
percentage roll. Country random samples actual country columns, preserving their
multiplicity. These are explicit local policies, not recovered server formulas.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from random import Random
import re

from app.business.card_issuance import CardChannel, CardIssuance
from app.business.player_services import PlayerServices, integer
from app.business.reward_delivery import grant_or_parcel
from app.business.decks import character_id
from app.business.skill_growth import experience_required, grow_skill

POLICY = "patrol-rewards-v1"
SKILL_EXP = "item11_0000601"
LEDGER = "storyRewardIssuancesV1"
RATIO_REPAIRS = frozenset(f"quest_1_{quest:04}_06_100{slot}" for quest in range(3, 9) for slot in (1, 2))

FIXED = {"A": ("item01_0033001", 1), "B": ("item01_0054001", 1), "C": ("item11_0000101", 5000)}


def digest(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class StoryRewards(PlayerServices):
    @staticmethod
    def ratio_interval(row: dict, slot: int) -> tuple[int, int]:
        low, high = (integer(row.get(f"ratio{slot}{bound}"), 0) for bound in ("min", "max"))
        # Bundle evidence: twelve q3..q8 road pools contain ratio1min=20,
        # ratio1max=10. Local compatibility sorts ONLY this witnessed interval;
        # never alter the source/digest or accept arbitrary reversed intervals.
        if (row.get("id") in RATIO_REPAIRS and slot == 1 and (low, high) == (20, 10)
                and row.get("itemId1") == "item11_0000501"):
            return high, low
        return low, high

    def source(self, source_id: str) -> dict:
        if source_id.startswith("reward03_"):
            table = "reward03_questIndex"
        elif re.fullmatch(r"quest_1_000[1-8]_.+", source_id):
            table = "_".join(source_id.split("_")[:3]) + "_reward"
        else:
            raise ValueError("unsupported story reward source: " + source_id)
        row = self.table(table).get(source_id)
        if not isinstance(row, dict):
            raise ValueError("story reward source not found: " + source_id)
        return row

    def countries(self, code: str) -> list[tuple[str, str]]:
        base, mode = code.rsplit("_", 1)
        if mode not in {"self", "random"}:
            raise ValueError("unsupported country reward mode")
        row = self.table("reward99_country").get(base, {})
        choices = sorted((key, value) for key, value in row.items()
                         if re.fullmatch(r"country\d+", key) and value not in (None, "", "none"))
        if not choices:
            raise ValueError("country reward has no candidates: " + code)
        return choices

    def groups(self, row: dict) -> dict[str, list[int]]:
        groups = {}
        for slot in range(1, 11):
            item = row.get(f"itemId{slot}")
            if item in (None, "", "none"):
                continue
            group = row.get(f"group{slot}")
            if not isinstance(group, str) or not group:
                raise ValueError("story reward group missing")
            low, high = self.ratio_interval(row, slot)
            minimum, maximum = (integer(row.get(f"count{slot}{bound}"), 1) for bound in ("min", "max"))
            if high < low or maximum < minimum or (group == "none" and high > 100):
                raise ValueError("invalid story reward interval")
            if high:
                groups.setdefault(f"none:{slot}" if group == "none" else group, []).append(slot)
        return groups

    def select(self, source_id: str, seed: str, country: str, *, skip: set[str] = frozenset()) -> dict:
        row = self.source(source_id)
        components, rewards = {}, {}
        for group, slots in self.groups(row).items():
            if group in skip or (group.startswith("none:") and "none" in skip):
                continue
            rng = Random(f"{POLICY}:{seed}:{source_id}:{group}")
            weights = [rng.randint(*self.ratio_interval(row, s)) for s in slots]
            ticket = rng.randrange(100 if group.startswith("none:") else max(1, sum(weights)))
            selected = None
            for slot, weight in zip(slots, weights):
                ticket -= weight
                if ticket < 0:
                    selected = slot
                    break
            component = dict(issued=True, slot=selected, reward={})
            if selected is not None:
                item = row[f"itemId{selected}"]
                amount = rng.randint(integer(row[f"count{selected}min"], 1), integer(row[f"count{selected}max"], 1))
                if item.startswith("country_"):
                    choices = self.countries(item)
                    selected_country, concrete = (next(((c, v) for c, v in choices if c == country), (None, None))
                        if item.endswith("_self") else rng.choice(choices))
                    if concrete is None:
                        raise ValueError("player country absent in reward source")
                    component.update(country=selected_country, countrySource=item,
                                     countrySourceDigest=digest(dict(choices)))
                    item = concrete
                component.update(itemId=item, count=amount, reward={item: amount})
                rewards[item] = rewards.get(item, 0) + amount
            components[group] = component
        receipt = dict(policyVersion=POLICY, seed=seed, country=country, sourceId=source_id,
                       sourceDigest=digest(row), components=components, reward=rewards)
        if row.get("id") in RATIO_REPAIRS and (row.get("ratio1min"), row.get("ratio1max")) == (20, 10):
            receipt["sourceCorrections"] = dict(policy="story-reversed-interval-v1", field="ratio1",
                original=[20, 10], applied=[10, 20], source="待验证：本服兼容；原表不改")
        return receipt

    def issue(self, player: dict, source_id: str, issuance: str, seed: str, now: int,
              *, skip: set[str] = frozenset()) -> dict:
        previous = player.get(LEDGER, {}).get(issuance)
        if previous:
            return dict(previous, replay=True)
        receipt = self.select(source_id, seed, player["entity"]["country"], skip=skip)
        skill = receipt["reward"].get(SKILL_EXP, 0)
        receipt["skillGrowth"] = self.grow_skills(player, skill) if skill else {}
        # Unusable skill EXP remains auditable; it is never an inventory item.
        receipt["skillOverflow"] = skill if skill and not receipt["skillGrowth"] else 0
        inventory = {k: v for k, v in receipt["reward"].items() if k != SKILL_EXP}
        before = set(player["characters"])
        balance = player["resources"]["gold"]["amount"]
        overflow = grant_or_parcel(self.service, player, inventory, issuance_id=issuance,
            authority=POLICY, reference=source_id, created_time=now,
            card_issuance=CardIssuance(CardChannel.STORY, source_id)) if inventory else {}
        receipt.update(issued=True, issuedId=issuance, createdAt=now, toInbox=overflow,
                       goldDelta=player["resources"]["gold"]["amount"] - balance,
                       characterIds=sorted(set(player["characters"]) - before), originalFullRewardIssued=not skip)
        player.setdefault(LEDGER, {})[issuance] = deepcopy(receipt)
        return receipt

    def grow_skills(self, player: dict, gained: int) -> dict:
        result = {}
        for raw in player["decks"]["quest"]["0"]["ids"].values():
            if raw == "empty":
                continue
            key = character_id(raw)
            card = player["characters"][key]
            for slot, selected in card.get("skills", {}).items():
                if (not isinstance(selected, dict) or selected.get("id") in (None, "", "none", "empty")
                        or selected.get("learning", 99) > card.get("grade", 1)):
                    continue
                if not isinstance(self.table("skill").get(selected["id"]), dict):
                    continue  # Historical skill IDs cannot block reward settlement.
                before = deepcopy(selected)
                selected.update(grow_skill(self, selected, gained))
                result.setdefault(key, {})[slot] = dict(before=before, after=deepcopy(selected), gained=gained)
        return result

    def skill_wire(self, player: dict, formation: dict) -> dict:
        from app.business.combat_rules import POSITIONS
        def ratio(skill):
            if not isinstance(skill, dict):
                return None
            definition = self.table("skill").get(skill.get("id"))
            if not isinstance(definition, dict):
                return None
            try:
                level = integer(skill.get("level"), 1)
                if level >= integer(definition.get("changeLevel"), 1):
                    return 100.0
                growth = self.table("skillLevel").get(str(level+1), {})
                threshold = experience_required(growth, definition)
                experience = integer(skill.get("exp", 0))
            except ValueError:
                return None
            return float(min(99, experience*100 // threshold))
        result = {}
        for slot, order in enumerate(POSITIONS):
            raw = formation["deck"]["ids"].get(str(slot), "empty")
            if raw == "empty":
                continue
            key = character_id(raw)
            for index, before in formation["characters"].get(key, {}).get("skills", {}).items():
                after = player["characters"].get(key, {}).get("skills", {}).get(index)
                previous_ratio, after_ratio = ratio(before), ratio(after)
                if previous_ratio is None or after_ratio is None:
                    continue
                try:
                    wire_slot = str(int(index)+1)
                except (ValueError, TypeError):
                    continue
                result.setdefault(order, {})[wire_slot] = dict(prevRatio=previous_ratio, afterRatio=after_ratio,
                    levelUpCount=float(max(0, integer(after.get("level"), 1)-integer(before.get("level"), 1))),
                    changeId=after["id"] if after["id"] != before["id"] else "none")
        return result

    def components(self) -> tuple[dict, dict, str, str]:
        section = self.table("quest_1_0001").get("1_1_1", {})
        reward_id = section.get("firstClearReward")
        row = self.table("quest_1_0001_reward").get(reward_id)
        if not isinstance(row, dict):
            raise ValueError("story first-clear reward source not found")
        rewards, components = {}, {}
        for group, (item, amount) in FIXED.items():
            slots = [i for i in range(1, 11) if row.get(f"group{i}") == group]
            if len(slots) != 1:
                raise ValueError("story fixed reward group changed")
            slot = slots[0]
            if (row.get(f"itemId{slot}") != item or row.get(f"count{slot}min") != amount
                    or row.get(f"count{slot}max") != amount):
                raise ValueError("story fixed reward source changed")
            rewards[item] = amount
            components[group] = dict(issued=False, itemId=item, count=amount)
        components.update(D=dict(issued=False, reason="country random deferred"),
                          none=dict(issued=False, reason="special group deferred"))
        return rewards, components, reward_id, digest(dict(section=section, reward=row))

    def grant(self, player: dict, run: dict, now: int) -> dict:
        rewards, components, source_id, source_digest = self.components()
        run_id = run["runId"]
        issuance = "story-mvp:" + run_id
        before = set(player["characters"])
        balance = player["resources"]["gold"]["amount"]
        to_inbox = grant_or_parcel(self.service, player, rewards, issuance_id=issuance,
                                   authority="story-quest-mvp", reference=run_id, created_time=now,
                                   card_issuance=CardIssuance(CardChannel.STORY, source_id))
        for group in FIXED:
            components[group]["issued"] = True
            components[group]["issuedId"] = issuance
        # grant_or_parcel replaces the player dict on direct delivery. Reacquire
        # ledger references in the caller, never mutate a detached run object.
        return dict(issuedId=issuance, runId=run_id, sourceId=source_id, sourceDigest=source_digest,
                    components=components, reward=deepcopy(rewards), toInbox=deepcopy(to_inbox),
                    characterIds=sorted(set(player["characters"]) - before),
                    goldDelta=player["resources"]["gold"]["amount"] - balance, createdAt=now,
                    originalFullRewardIssued=False)
