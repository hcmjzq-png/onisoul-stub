"""Highest observed grade by character variant, in the player's saved state."""
from collections.abc import Iterable, Iterator
import re

API = "politic/mypage/getCharacterCollection"
HISTORY = "characterCollectionV1"
_BASE_ID = re.compile(r"chara1_([0-9]{5})_([0-9]{2})")


def _grade(value: object) -> int:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if 1 <= value <= 10 and value == int(value):
            return int(value)
    return 0


def _grades(cards: Iterable[object]) -> Iterator[tuple[str, int]]:
    for card in cards:
        if not isinstance(card, dict):
            continue
        base = card.get("baseId")
        grade = _grade(card.get("grade"))
        if grade and isinstance(base, str) and _BASE_ID.fullmatch(base):
            yield base, grade


def record(player: dict, cards: Iterable[object]) -> None:
    """Record cards in the same draft as their acquisition, evolution or removal."""
    for base, grade in _grades(cards):
        history = player.setdefault(HISTORY, {})
        if not isinstance(history, dict):
            raise ValueError("invalid saved character collection")
        if grade > _grade(history.get(base)):
            history[base] = grade


def projection(player: dict) -> dict[str, int]:
    """Read durable history and observable old inventory without rewriting the save."""
    grades = {}
    history = player.get(HISTORY)
    if isinstance(history, dict):
        for base, value in history.items():
            grade = _grade(value)
            if grade and isinstance(base, str) and _BASE_ID.fullmatch(base):
                grades[base] = grade
    for inventory in ("characters", "storedCharacters"):
        cards = player.get(inventory)
        if isinstance(cards, dict):
            for base, grade in _grades(cards.values()):
                grades[base] = max(grades.get(base, 0), grade)
    return {str(int(base[7:].replace("_", ""))): grade for base, grade in grades.items()}
