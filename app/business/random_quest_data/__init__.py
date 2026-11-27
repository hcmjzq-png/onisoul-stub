"""Read-only, SHA256 checked original quest_2 content and reward dependencies."""
from __future__ import annotations

from bisect import bisect_right
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from pathlib import Path
from typing import Any

from app.tables import TableError


class RandomQuestData:
    def __init__(self, root: Path | None = None) -> None:
        root = root or Path(__file__).parent
        self.manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        self.tables = {}
        for filename, proof in self.manifest["tables"].items():
            if Path(filename).name != filename:
                raise ValueError("unsafe random quest table path")
            raw = (root / filename).read_bytes()
            if hashlib.sha256(raw).hexdigest() != proof["sha256"]:
                raise ValueError("random quest table SHA256 mismatch: " + filename)
            rows = json.loads(raw.decode("utf-8-sig"))[Path(filename).stem]
            if len(rows) != proof["rows"]:
                raise ValueError("random quest table row count mismatch")
            self.tables[Path(filename).stem] = rows
        self.version = hashlib.sha256((root / "manifest.json").read_bytes()).hexdigest()
        self.routes = {}
        for index in self.tables["quest_2_index"].values():
            if index["enable"] is not True:
                continue
            quest = index["questNo"]
            sections = sorted(self.tables[f"quest_2_{quest:04}"].values(), key=lambda r: r["sectionNo"])
            ends, total = [], 0
            for row in sections[:-1]:
                if row["stepCount"] <= 0 or row["cost"] not in (3, 4, 5):
                    raise ValueError("invalid random quest section")
                total += row["stepCount"]
                ends.append(total)
            if total != index["areaStep1"] or total != 2500 or sections[-1]["stepCount"] != -1:
                raise ValueError("invalid random quest terminal sentinel")
            self.routes[quest] = dict(sections=sections, ends=ends, steps=total,
                paidTotal=sum(r["cost"] * r["stepCount"] for r in sections[:-1]))
        if set(self.routes) != set(range(1, 6)):
            raise ValueError("random quest requires five enabled original routes")
        self.validate_references()

    def reward(self, source: str) -> dict:
        table = "reward11_treasurebox" if source.startswith("reward11_") else "_".join(source.split("_")[:3]) + "_reward"
        row = self.tables.get(table, {}).get(source)
        if not isinstance(row, dict):
            raise ValueError("missing original random reward: " + source)
        return row

    def section(self, quest: int, step: int) -> dict:
        route = self.routes[quest]
        if not 0 <= step <= route["steps"]:
            raise ValueError("random step out of bounds")
        return route["sections"][bisect_right(route["ends"], step)]

    @staticmethod
    def events(row: dict) -> list[list]:
        return [row[f"event{i}"] for i in range(1, 16) if row.get(f"event{i}", [0])[0] > 0]

    def validate_references(self) -> None:
        for route in self.routes.values():
            for row in route["sections"]:
                for key in ("firstClearReward", "clearReward", "itemComplete"):
                    if row.get(key) not in (None, "", "none"):
                        self.reward(row[key])
                for event in self.events(row):
                    if len(event) != 7 or event[1] not in {2, 3, 6, 7, 9}:
                        raise ValueError("unsupported random quest original event")
                    ids = event[4:7] if event[1] in {6, 7} else event[3:4]
                    for source in ids:
                        if source not in (None, "", "none"):
                            self.reward(source)
                    if event[1] in {6, 7} and event[3] not in self.tables["monster_random_1"]:
                        raise ValueError("missing original random monster")
        expected = {f"reward11_{metal}_{i:03}" for metal in ("bronze", "silver", "gold") for i in range(1, 4)}
        if set(self.tables["reward11_treasurebox"]) != expected:
            raise ValueError("nine original treasure pools required")


@lru_cache(maxsize=1)
def original_data() -> RandomQuestData:
    return RandomQuestData()


class RandomCatalog:
    """Overlay only this service's readers; never alter the shared story catalog."""
    def __init__(self, base: Any, data: RandomQuestData) -> None:
        self.base, self.data = base, data

    def load(self, name: str) -> dict:
        name = name.removesuffix(".json")
        own = self.data.tables.get(name)
        if own is None:
            return self.base.load(name)
        try:
            base = self.base.load(name)
        except TableError:
            base = {}
        return deepcopy({**base, **own})


class RandomServiceView:
    def __init__(self, service: Any, data: RandomQuestData) -> None:
        self.base = service
        self.catalog = RandomCatalog(service.catalog, data)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.base, name)
