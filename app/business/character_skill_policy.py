"""SERVER_COMPAT_SKILL_POLICY: replaceable lottery/awakening skill selection.

The original refresh tables supply legal IDs, NOT original initial-skill odds
or per-character innate skills. We use uniform selection without replacement,
conservatively applying skill inheritance class/grade/sex limits. These choices
and G2/G4/G6 presets are server compatibility policy; see the batch audit report.
Wire fields are bundle-backed (CharacterStatus/Skill); initial level/EXP and
visibility are compatibility defaults, 待验证 against the original server.
"""
from __future__ import annotations

from secrets import choice
from typing import Any

from app.business.player_services import integer
from app.tables import TableError, UnknownTableError

SERVER_COMPAT_SKILL_POLICY = "refresh-pools-uniform-v1"
AWAKENING_SLOTS = {"0": 2, "1": 4, "2": 6}
EMPTY_IDS = (None, "", "empty", "none")


class CharacterSkillPolicy:
    def __init__(self, catalog: Any) -> None:
        self.catalog = catalog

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
        except TableError as exc:
            raise ValueError("stub has no assets: required skill table") from exc
        candidates = []
        for key, row in pool.items():
            code = row.get("id")
            definition = definitions.get(code)
            if code != key or not isinstance(code, str) or not isinstance(definition, dict):
                raise ValueError("no stub response: invalid refresh skill reference")
            if code in excluded or definition.get("type") not in ("battle", "politic"):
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
        return {"id": choice(candidates), "learning": float(threshold),
                "level": 1.0, "exp": 0.0, "visible": True}

    def initial(self, source: dict) -> dict:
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
