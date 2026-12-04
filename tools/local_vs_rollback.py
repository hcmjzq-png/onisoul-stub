"""Restore a sealed local VS acceptance checkpoint without reverting unrelated play.

The private JSON has before/after maps keyed by existing player ID. Only VS
balances, inventory and the explicitly prepared defense deck can be reversed.
Revisions, elapsed action-point recovery and instance high-water marks survive.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Callable


def restore(checkpoint: dict, *, atomic: Callable | None = None) -> dict:
    from app import state
    from app.business.local_compat.local_state_debug import differences, apply_inverse
    from app.business.normal_vs import UNDONE

    if atomic is None:
        from app import environment
        if environment.identity().get("environment") != "local-test":
            raise ValueError("VS acceptance rollback is local-test only")

    before, after = checkpoint.get("before"), checkpoint.get("after")
    if not isinstance(before, dict) or not before or not isinstance(after, dict) or set(before) != set(after):
        raise ValueError("matching before/after player snapshots required")
    allowed = {"resources", "tactics", "souls", "items", "characters", "equips", "counters", "localVsV1", "countryRankId"}
    changes, identities = {}, {}
    for pid in before:
        changes[pid] = []
        for change in differences(before[pid], after[pid]):
            path = change["path"]
            if path == ["counters", "nextBuildingId"]:
                continue
            if path[0] in allowed or path == ["entity", "exp"]:
                changes[pid].append(change)
        for kind in ("attack", "defense"):
            old = before[pid].get("decks", {}).get(kind, {})
            new = after[pid].get("decks", {}).get(kind, {})
            # Diff the prepared page directly: a previously absent attack
            # group must not hide page zero or absorb unrelated new pages.
            for change in differences({"0": old["0"]} if "0" in old else {},
                                      {"0": new["0"]} if "0" in new else {}):
                changes[pid].append(dict(change, path=["decks", kind, *change["path"]]))
        original = before[pid].get("localVsV1", {})
        final = after[pid].get("localVsV1", {})
        identities[pid] = (set(final.get("receipts", {})) - set(original.get("receipts", {}))
                           | set(final.get("trophyOperations", {})) - set(original.get("trophyOperations", {})))
    with (atomic or state.atomic)(player_ids=tuple(sorted(before))) as unit:
        for pid in before:
            apply_inverse(unit.players[pid], changes[pid])
            if identities[pid]:
                markers = unit.players[pid].setdefault(UNDONE, {})
                for operation in identities[pid]:
                    markers[operation] = True
    return dict(restored=True, players=len(before), changes=sum(map(len, changes.values())),
                retired_operations=sum(map(len, identities.values())))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", required=True, type=Path)
    parser.add_argument("--config", type=Path, default=Path(os.environ["LOCALAPPDATA"]) /
                        "OniSoul/environments/profiles.local.json")
    args = parser.parse_args()
    from tools.local_raid_debug import RaidDebug
    local = RaidDebug(args.config)  # Validates the existing local instance identity.
    local.check_server()
    checkpoint = json.loads(args.checkpoint.read_text(encoding="utf-8-sig"))
    result = restore(checkpoint)
    args.checkpoint.with_suffix(".restored.local.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
