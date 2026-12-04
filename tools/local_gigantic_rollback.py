"""Reverse a sealed local giant-raid batch, retaining spent request identities."""
from copy import deepcopy
from typing import Any, Callable


def restore(checkpoint: dict, *, atomic: Callable[..., Any] | None=None) -> dict:
    from app import state, environment
    from app.business.gigantic_raids import KEY, LEDGER
    from app.business.item_delivery import RETIRED_PATHS
    from app.business.local_compat.local_state_debug import differences, apply_inverse

    if atomic is None and environment.identity().get("environment")!="local-test":
        raise ValueError("gigantic rollback requires local-test")
    before,after=checkpoint.get("before"),checkpoint.get("after")
    if not before or not isinstance(before,dict) or not isinstance(after,dict) or set(before)!=set(after):
        raise ValueError("matching sealed before/after players required")
    if "sharedBefore" not in checkpoint or "sharedAfter" not in checkpoint:
        raise ValueError("sealed shared event snapshots required")
    allowed={"souls","items","characters","tactics","counters","resources",
             "socialInbox","socialInboxIssuances","missions","missionProgress","unlockBits"}
    entity_paths={"country","level","exp","cap"}
    deltas={}
    for pid in before:
        deltas[pid]=[]
        for change in differences(before[pid],after[pid]):
            path=change["path"]
            if path==["_revision"] or tuple(path) in RETIRED_PATHS or path[0]==LEDGER:
                continue
            if path[0] in ("actionPoints","decks"):
                continue
            if not (path[0] in allowed or len(path)==2 and path[0]=="entity" and path[1] in entity_paths):
                raise ValueError("unexpected gigantic rollback path: "+".".join(path))
            deltas[pid].append(change)
        for change in differences({"battlePoint":before[pid].get("actionPoints",{}).get("battlePoint")},
                                  {"battlePoint":after[pid].get("actionPoints",{}).get("battlePoint")}):
            deltas[pid].append(dict(change,path=["actionPoints",*change["path"]]))
        old_deck=before[pid].get("decks",{}).get("quest",{})
        new_deck=after[pid].get("decks",{}).get("quest",{})
        for change in differences({"0":old_deck["0"]} if "0" in old_deck else {},
                                  {"0":new_deck["0"]} if "0" in new_deck else {}):
            deltas[pid].append(dict(change,path=["decks","quest",*change["path"]]))
    old=checkpoint["sharedBefore"] or {"events":{}}
    final=checkpoint["sharedAfter"] or {"events":{}}
    for identity,event in final["events"].items():
        if event==old["events"].get(identity):
            continue
        if any(not set(country["members"])<=set(before) for country in event["countries"].values()):
            raise ValueError("other participants changed this event; retain current state")
    retired=0
    with (atomic or state.atomic)(player_ids=tuple(sorted(before)),shared_keys=(KEY,))as unit:
        if unit.records[KEY]!=checkpoint["sharedAfter"]:
            raise ValueError("shared gigantic events changed after sealing")
        for pid in before:
            player=unit.players[pid]
            if player.get(LEDGER)!=after[pid].get(LEDGER):
                raise ValueError("gigantic actor ledger changed after sealing")
            apply_inverse(player,deltas[pid])
            if "quest" not in before[pid].get("decks",{}) and player.get("decks",{}).get("quest")=={}:
                player["decks"].pop("quest")
            original=deepcopy(before[pid].get(LEDGER) or {"events":{},"operations":{}})
            for operation,receipt in after[pid].get(LEDGER,{}).get("operations",{}).items():
                if operation not in original["operations"]:
                    original["operations"][operation]=dict(signature=receipt["signature"],eventId=receipt["eventId"],undone=True)
                    retired+=1
            player[LEDGER]=original
        restored=deepcopy(old)
        if final.get("_revision") is not None:restored["_revision"]=final["_revision"]
        unit.records[KEY]=restored
    return dict(restored=True,players=len(before),retiredOperations=retired,
                reversedPaths=sum(map(len,deltas.values())))
