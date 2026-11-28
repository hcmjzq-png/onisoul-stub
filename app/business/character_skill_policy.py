"""SERVER_COMPAT_SKILL_POLICY: shared new-card/awakening skill selection.

The original refresh tables supply legal IDs, NOT original initial-skill odds
or per-character innate skills. Generic defaults use uniform selection without
replacement, with conservative inheritance class/grade/sex limits. Curated
character pools have their own explicitly configured weights/odds. These choices
and G2/G4/G6 presets are server compatibility policy; see the batch audit report.
Wire fields are bundle-backed (CharacterStatus/Skill); initial level/EXP and
visibility are compatibility defaults. Visible unopened names follow
CharacterConflatePreviewSkill.cs:211; original acquisition odds are 待验证.
"""
from __future__ import annotations

from fractions import Fraction
from math import lcm
from secrets import choice, randbelow
from typing import Any

from app.business.player_services import integer
from app.business.character_skill_eligibility import issuance_rule_status
from app.business.character_unique_skills import SLOT_NAMES, character_config, load_config
from app.tables import TableError, UnknownTableError

SERVER_COMPAT_SKILL_POLICY = "combat-safe-curated-presets-v2"
AWAKENING_SLOTS = {"0": 2, "1": 4, "2": 6}
EMPTY_IDS = (None, "", "empty", "none")


class CharacterSkillPolicy:
    def __init__(self, catalog: Any, *, config: dict | None = None) -> None:
        self.catalog = catalog
        self.config = load_config() if config is None else config
        self._checked: dict[str, tuple[dict, str, str]] = {}

    def ready(self, definition: dict, messages: dict) -> bool:
        from app.business.player_skill_effects import skill_description

        code, description = definition["id"], skill_description(messages, definition)
        cached = self._checked.get(code)
        if cached is None or cached[:2] != (definition, description):
            cached = (definition.copy(), description, issuance_rule_status(definition, messages))
            self._checked[code] = cached
        return cached[2] == "ready"

    @staticmethod
    def material(source: dict) -> bool:
        # DeckScene.cs:637,656,675,703: these cards cannot be put in a deck.
        # 60001 is an inheritance donor, not an ordinary combat character:
        # keep explicitly supplied donor skills, never invent random ones.
        code = source.get("characterCode", 0)
        return code in (60000, 60001) or 65536 - code < 10

    @staticmethod
    def record(code: str, threshold: int) -> dict:
        return {"id": code, "learning": float(threshold),
                "level": 1.0, "exp": 0.0, "visible": True}

    def unique(self, source: dict, threshold: int, excluded: set[str],
               definitions: dict, messages: dict) -> tuple[str | None, set[str]]:
        entry = character_config(source, self.config)
        reserved = {item["skill_id"] for rule in entry.get("slots", {}).values() for item in rule["pool"]}
        rule = entry.get("slots", {}).get(SLOT_NAMES[threshold])
        if not rule:
            return None, reserved
        # Validate before the chance roll; broken config must never become a
        # probabilistic production error or silently degrade a guaranteed roll.
        for item in rule["pool"]:
            definition = definitions.get(item["skill_id"])
            if not isinstance(definition, dict) or not self.ready(definition, messages):
                raise ValueError("no stub response: configured unique skill is not combat executable")
        if rule["mode"] == "chance":
            probability = Fraction(str(rule["chance"]))
            if randbelow(probability.denominator) >= probability.numerator:
                return None, reserved
        candidates = [item for item in rule["pool"] if item["skill_id"] not in excluded]
        if not candidates:
            raise ValueError("no stub response: unique skill pool exhausted")
        # Exact decimal weights avoid float overflow and do not quantize small
        # probabilities to a fixed million-ticket grid.
        weights = [Fraction(str(item["weight"])) for item in candidates]
        denominator = lcm(*(weight.denominator for weight in weights))
        tickets = [int(weight * denominator) for weight in weights]
        ticket = randbelow(sum(tickets))
        for item, weight in zip(candidates, tickets):
            ticket -= weight
            if ticket < 0:
                return item["skill_id"], reserved
        return candidates[-1]["skill_id"], reserved

    def select(self, source: dict, threshold: int, excluded: set[str]) -> dict | None:
        try:
            pool = self.catalog.load(f"skillRefreshG{threshold}")
        except (UnknownTableError, KeyError):
            # Legacy partial catalogs do not declare refresh tables. Never
            # substitute debug/fabricated IDs; production declares all three.
            return None
        except TableError as exc:
            raise ValueError("stub has no assets: required awakening pool") from exc
        try:
            definitions = self.catalog.load("skill")
            messages = self.catalog.load("skillMessage.json")
        except TableError as exc:
            raise ValueError("stub has no assets: required skill table") from exc
        code, reserved = self.unique(source, threshold, excluded, definitions, messages)
        if code is not None:
            return self.record(code, threshold)
        candidates = []
        for key, row in pool.items():
            code = row.get("id")
            definition = definitions.get(code)
            if (code != key or not isinstance(code, str) or not isinstance(definition, dict)
                    or definition.get("id") != code):
                raise ValueError("no stub response: invalid refresh skill reference")
            if code in excluded | reserved or not self.ready(definition, messages):
                continue
            classes = definition.get("inheritClass", [])
            if "all" not in classes and source.get("troopClass") not in classes:
                continue
            if integer(definition.get("inheritGrade"), 1, 10) > threshold:
                continue
            allowed = True
            for condition in definition.get("inheritConditions", []):
                parts = condition.split("_")
                if len(parts) < 3 or parts[:2] != ["sex", "invalid"]:
                    # Unknown acquisition constraints are excluded, not guessed.
                    allowed = False
                    break
                if source.get("sex") is None or source["sex"] in parts[2:]:
                    allowed = False
                    break
            if allowed:
                candidates.append(code)
        if not candidates:
            raise ValueError("no stub response: no compatible awakening skill")
        return self.record(choice(candidates), threshold)

    def initial(self, source: dict) -> dict:
        if self.material(source):
            return {}
        skills = {}
        used = set()
        for slot, threshold in AWAKENING_SLOTS.items():
            skill = self.select(source, threshold, used)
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
        used = {skill["id"] for skill in skills.values() if skill.get("id") not in EMPTY_IDS}
        for slot, threshold in AWAKENING_SLOTS.items():
            if not old_grade < threshold <= new_grade:
                continue
            if any(skill.get("id") not in EMPTY_IDS and skill.get("learning") == threshold
                   for skill in skills.values()):
                continue
            if skills.get(slot, {}).get("id") not in EMPTY_IDS:
                continue
            skill = self.select(source, threshold, used)
            if skill is not None:
                skills[slot] = skill
                used.add(skill["id"])
        if skills:
            card["skills"] = skills
