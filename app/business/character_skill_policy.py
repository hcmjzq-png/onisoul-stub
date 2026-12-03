"""Channel-gated G2/G4/G6 presets and evolution for newly empty slots.

The original refresh tables supply candidate IDs. Issuance uses a uniform,
rarity-1 subset and separately approved exact-channel slot rules. The paid
refresh endpoint keeps the unfiltered original tables and their own weights.
"""
from __future__ import annotations

from fractions import Fraction
from math import lcm
from secrets import choice, randbelow
from typing import Any

from app.business.card_issuance import CARD_ISSUANCE, GENERIC_ISSUANCE, CardIssuance
from app.business.character_inheritance import CharacterInheritance
from app.business.character_material_rewards import MATERIAL_REWARDS
from app.business.character_skill_eligibility import issuance_rule_status
from app.business.character_unique_skills import SLOT_NAMES, approvals, load_config
from app.tables import TableError, UnknownTableError

AWAKENING_SLOTS = {"0": 2, "1": 4, "2": 6}
EMPTY_IDS = (None, "", "empty", "none")


def skill_policy(service: Any) -> "CharacterSkillPolicy":
    policy = getattr(service, "_character_skill_policy", None)
    if policy is None:
        policy = service._character_skill_policy = CharacterSkillPolicy(service.catalog)
    return policy


class CharacterSkillPolicy:
    def __init__(self, catalog: Any, *, config: dict | None = None) -> None:
        self.catalog = catalog
        self.config = load_config() if config is None else config
        self.approved = approvals(self.config)
        self.donors = self.config.get("catalog_sync", {}).get("inheritance_materials", {})
        research = (rule for entry in self.config["characters"].values() for rule in entry["slots"].values())
        self.reserved_ids = (
            frozenset(self.config.get("research_blocklist", ()))
            | frozenset(self.config.get("catalog_sync", {}).get("research_blocklist", ()))
            | frozenset(item["skill_id"] for rule in (*research, *self.approved.values()) for item in rule["pool"])
        )
        self._checked: dict[tuple[str, bool], tuple[dict, str, str]] = {}

    def ready(self, definition: dict, messages: dict, *, generic: bool = False) -> bool:
        from app.business.player_skill_effects import skill_description

        key = definition["id"], generic
        description = skill_description(messages, definition)
        cached = self._checked.get(key)
        if cached is None or cached[:2] != (definition, description):
            cached = (definition.copy(), description, issuance_rule_status(definition, messages, generic=generic))
            self._checked[key] = cached
        return cached[2] == "ready"

    @staticmethod
    def material(source: dict) -> bool:
        # DeckScene.cs:637,656,675,703: these cards cannot be put in a deck.
        # 60001 is an inheritance donor with its own preset rules.
        code = source.get("characterCode", 0)
        return code in (60000, 60001) or 65536 - code < 10

    @staticmethod
    def record(code: str, threshold: int) -> dict:
        return {"id": code, "learning": float(threshold),
                "level": 1.0, "exp": 0.0, "visible": True}

    def validate_rule(self, rule: dict, definitions: dict, messages: dict) -> None:
        for item in rule["pool"]:
            definition = definitions.get(item["skill_id"])
            if (not isinstance(definition, dict) or definition.get("id") != item["skill_id"]
                    or type(definition.get("inheritFlag")) is not bool or not self.ready(definition, messages)):
                raise ValueError("no stub response: configured unique skill is not combat executable")

    def skill_tables(self) -> tuple[dict, dict]:
        try:
            return self.catalog.load("skill"), self.catalog.load("skillMessage.json")
        except (TableError, KeyError) as exc:
            raise ValueError("stub has no assets: required skill table") from exc

    def validate_issuance(self, base: str, source: dict, issuance: CardIssuance) -> None:
        # Validate a matching approval before a full-inventory parcel can bind it.
        if base in MATERIAL_REWARDS or self.material(source):
            self.donor_preset(dict(source, id=base), issuance)
            return
        scope = (issuance.channel, issuance.reference, base)
        rules = [self.approved[(*scope, slot)] for slot in SLOT_NAMES.values() if (*scope, slot) in self.approved]
        if rules:
            definitions, messages = self.skill_tables()
            for rule in rules:
                self.validate_rule(rule, definitions, messages)

    def donor_preset(self, source: dict, issuance: CardIssuance) -> dict[str, list[str]]:
        base = source.get("id")
        entry = self.donors.get(base)
        review = MATERIAL_REWARDS.get(base)
        if review and not review.allows(issuance):
            raise ValueError("inheritance material requires an approved reward source")
        if not review and (not entry or not entry["preset"]):
            return {}
        if review and (not entry or entry["preset"] or entry["item_id"] != review.item_id
                       or entry["candidates"].keys() != set(review.skills)
                       or any(set(slots) != set(SLOT_NAMES.values()) for slots in entry["candidates"].values())):
            raise ValueError("no stub response: invalid reviewed material preset")
        try:
            items = self.catalog.load("item01")
        except (TableError, KeyError) as exc:
            raise ValueError("stub has no assets: required inheritance material item table") from exc
        item = items.get(entry["item_id"], {})
        if (source.get("characterCode") != 60001 or item.get("category") != "character"
                or item.get("parameterId") != source["id"]):
            raise ValueError("no stub response: inheritance material identity mismatch")
        if review and item.get("enable") is not False:
            raise ValueError("no stub response: reviewed inheritance material item changed")
        if not review and item.get("enable") is not True:
            return {}
        definitions, messages = self.skill_tables()
        pool = {}
        for code, slots in entry["candidates"].items():
            definition = definitions.get(code, {})
            if definition.get("id") != code or definition.get("inheritFlag") is not True or not self.ready(definition, messages):
                raise ValueError("no stub response: invalid inheritance material skill")
            for slot in slots:
                pool.setdefault(slot, []).append(code)
        return pool

    def unique(self, source: dict, threshold: int, excluded: set[str], definitions: dict,
               messages: dict, issuance: CardIssuance) -> str | None:
        rule = self.approved.get((issuance.channel, issuance.reference, source.get("id"), SLOT_NAMES[threshold]))
        if not rule:
            return None
        # Validate before the chance roll; broken config must never become a
        # probabilistic production error.
        self.validate_rule(rule, definitions, messages)
        candidates = [item for item in rule["pool"] if item["skill_id"] not in excluded]
        if not candidates:
            return None  # An inherited skill may already occupy another slot.
        probability = Fraction(str(rule["chance"]))
        if probability < 1 and randbelow(probability.denominator) >= probability.numerator:
            return None
        # Exact decimal weights avoid float overflow and do not quantize small
        # probabilities to a fixed million-ticket grid.
        weights = [Fraction(str(item["weight"])) for item in candidates]
        denominator = lcm(*(weight.denominator for weight in weights))
        tickets = [int(weight * denominator) for weight in weights]
        ticket = randbelow(sum(tickets))
        for item, weight in zip(candidates, tickets):
            ticket -= weight
            if ticket < 0:
                return item["skill_id"]
        return candidates[-1]["skill_id"]

    def select(self, source: dict, threshold: int, excluded: set[str], *,
               issuance: CardIssuance = GENERIC_ISSUANCE) -> dict | None:
        try:
            pool = self.catalog.load(f"skillRefreshG{threshold}")
        except (UnknownTableError, KeyError):
            # Legacy partial catalogs do not declare refresh tables. Never
            # substitute debug/fabricated IDs; production declares all three.
            return None
        except TableError as exc:
            raise ValueError("stub has no assets: required awakening pool") from exc
        definitions, messages = self.skill_tables()
        code = self.unique(source, threshold, excluded, definitions, messages, issuance)
        if code is not None:
            return self.record(code, threshold)
        candidates = self.generic_candidates(source, threshold, excluded, pool, definitions, messages)
        if not candidates:
            raise ValueError("no stub response: no compatible awakening skill")
        return self.record(choice(candidates), threshold)

    def generic_candidates(self, source: dict, threshold: int, excluded: set[str], pool: dict,
                           definitions: dict, messages: dict) -> list[str]:
        candidates = []
        for key, row in pool.items():
            code = row.get("id")
            definition = definitions.get(code)
            if (code != key or not isinstance(code, str) or not isinstance(definition, dict)
                    or definition.get("id") != code):
                raise ValueError("no stub response: invalid refresh skill reference")
            rarity = definition.get("rarity")
            if (code in excluded or code in self.reserved_ids or type(rarity) is not int or rarity != 1
                    or not self.ready(definition, messages, generic=True)):
                continue
            try:
                eligible = CharacterInheritance.odds(definition, source, threshold) > 0
            except ValueError:
                continue
            if eligible:
                candidates.append(code)
        return candidates

    def initial(self, source: dict, *, issuance: CardIssuance = GENERIC_ISSUANCE) -> dict:
        if source.get("id") in MATERIAL_REWARDS or self.material(source):
            preset = self.donor_preset(source, issuance)
            # The reviewed Ohama draw chooses a candidate per physical slot.
            # Equal weights are a compatibility policy. Repeated IDs are valid.
            return {slot: self.record(choice(preset[name]), 1)
                    for slot, threshold in AWAKENING_SLOTS.items()
                    if (name := SLOT_NAMES[threshold]) in preset}
        skills = {}
        used = set()
        for slot, threshold in AWAKENING_SLOTS.items():
            skill = self.select(source, threshold, used, issuance=issuance)
            if skill is not None:
                skills[slot] = skill
                used.add(skill["id"])
        return skills

    def fill_crossed_slots(self, card: dict, source: dict, old_grade: int, new_grade: int) -> None:
        """Only fill this evolving card's newly crossed, empty grade slot.

        Preserve inherited/legacy slot layouts and existing presets, including
        saved thresholds outside G2/G4/G6. Never repair other cards on reads.
        """
        if self.material(source):
            return
        skills = card.get("skills") or {}
        issuance = CardIssuance.from_record(card.get(CARD_ISSUANCE))
        used = {skill["id"] for skill in skills.values() if skill.get("id") not in EMPTY_IDS}
        for slot, threshold in AWAKENING_SLOTS.items():
            if not old_grade < threshold <= new_grade:
                continue
            if any(skill.get("id") not in EMPTY_IDS and skill.get("learning") == threshold
                   for skill in skills.values()):
                continue
            if skills.get(slot, {}).get("id") not in EMPTY_IDS:
                continue
            skill = self.select(dict(source, id=card["baseId"]), threshold, used, issuance=issuance)
            if skill is not None:
                skills[slot] = skill
                used.add(skill["id"])
        if skills:
            card["skills"] = skills
