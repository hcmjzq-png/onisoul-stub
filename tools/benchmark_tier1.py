"""Offline synthetic getter/presentation comparison against an exact Git revision.

Does not open MySQL, call a running stub, or read live player state.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.business.gameplay import GameplayService
from app.business.player_services import PlayerServices
from app.business.registry import Registry
from app.tables import TableCatalog
from app.transport import patrol_assets
from tests.tier1_fixture import JsonStore, large_history


def baseline_module(ref: str, path: str):
    source = subprocess.check_output(["git", "show", f"{ref}:{path}"], cwd=ROOT, text=True)
    module = types.ModuleType("baseline_" + Path(path).stem)
    module.__file__ = str(ROOT / path)
    exec(compile(source, module.__file__, "exec"), module.__dict__)
    return module


def measure(action, count: int) -> dict:
    samples = []
    for _ in range(count):
        start = time.perf_counter()
        action()
        samples.append((time.perf_counter() - start) * 1000)
    return {"median_ms": round(statistics.median(samples), 4), "n": count,
            "min_ms": round(min(samples), 4), "max_ms": round(max(samples), 4)}


def presentation_fixture(stage: Path) -> str:
    root = stage / "presentation"
    root.mkdir(parents=True)
    records = []
    for i in range(124):
        relative = "app.unity3d" if i == 0 else "stq/" + hashlib.md5(str(i).encode()).hexdigest() + ".unity3d"
        target = root / relative
        target.parent.mkdir(exist_ok=True)
        content = ("synthetic-bundle-" + str(i)).encode()
        target.write_bytes(content)
        records.append(dict(file=relative, bytes=len(content), sha256=hashlib.sha256(content).hexdigest()))
    (root / "presentation-manifest.json").write_text(json.dumps(dict(
        schema="story-presentation-delivery-v1", issues=[], files=records)))
    return records[-1]["file"]


def run(ref: str, count: int) -> dict:
    old_game = baseline_module(ref, "app/business/gameplay.py")
    old_players = baseline_module(ref, "app/business/player_services.py")
    old_game.PlayerServices = old_players.PlayerServices
    tables = ROOT / "tests/fixtures/gameplay/tables"
    with patch("time.time", return_value=1000):
        initial = GameplayService(catalog=TableCatalog(tables), load_state=lambda p: {})._create_player(
            "p", username="synthetic")
        fixture = large_history(initial)
        old_store, new_store = JsonStore(fixture), JsonStore(fixture)
        old = old_game.GameplayService(catalog=TableCatalog(tables), load_state=old_store.load, save_state=old_store.save)
        new = GameplayService(catalog=TableCatalog(tables), load_state=new_store.load,
            save_state=new_store.save, read_version=new_store.version)
        registries = (old.register(Registry()), new.register(Registry()))
        apis = ("deck/getDecks", "deck/getCharacterStoreInfo", "deck/getProtectedCharacterIds",
                "common/getCharacters", "politic/mission/getStatesFromAllMissions")
        results = {}
        cold = measure(lambda: registries[1].dispatch(apis[0], {}, {"playerId": "p"}), 1)
        # Count ONLY scene-window reuse; cache TTL is held inside this synthetic
        # measurement, not increased in the application configuration.
        with patch("app.business.read_snapshots.time.monotonic", return_value=time.monotonic()):
            for api in apis:
                expected = registries[0].dispatch(api, {}, {"playerId": "p"})
                actual = registries[1].dispatch(api, {}, {"playerId": "p"})
                if actual != expected:
                    raise AssertionError(f"wire mismatch: {api}")
                before = measure(lambda: registries[0].dispatch(api, {}, {"playerId": "p"}), count)
                after = measure(lambda: registries[1].dispatch(api, {}, {"playerId": "p"}), count)
                results[api] = {"before": before, "after": after,
                    "speedup": round(before["median_ms"] / after["median_ms"], 2)}
        history_unchanged = old_store.raw == new_store.raw
    old_patrol = baseline_module(ref, "app/transport/patrol_assets.py")
    with tempfile.TemporaryDirectory(prefix="tier1-presentation-") as temp:
        stage = Path(temp)
        relative = presentation_fixture(stage)
        old_patrol.presentation_file(stage, relative)
        patrol_assets.presentation_file(stage, relative)
        presentation = {"before": measure(lambda: old_patrol.presentation_file(stage, relative), count),
                        "after": measure(lambda: patrol_assets.presentation_file(stage, relative), count)}
    return {"baseline": ref, "python": sys.version.split()[0], "fixture_bytes": len(new_store.raw.encode()),
            "fixture_characters": len(fixture["characters"]),
            "cold_first_getDecks": cold, "getters": results, "presentation_124": presentation,
            "old_full_loads": old_store.reads, "new_full_loads": new_store.reads,
            "old_writes": old_store.writes, "new_writes": new_store.writes,
            "wire_equal": True, "history_unchanged": history_unchanged,
            "limits": "Synthetic offline CPU/JSON workload; version probe is in memory. No MySQL/network/client timing."}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", default="e9466c977da829cb47bcfef6ecb2520dee13d9d3")
    parser.add_argument("--samples", type=int, default=15)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.baseline, args.samples)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__": main()
