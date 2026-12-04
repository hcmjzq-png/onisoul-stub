"""Bounded local reset with ordered cross-player locks and guarded full undo."""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
import json
import re
import time

from app import db, environment
from app.business import decks, response_shapes
from app.business import eventcodes, invitations
from app.business.item_delivery import EQUIP_HIGH_WATER
from app.business.player_services import integer

API = "debug/resetPlayer"
NAMESPACE = "local_player_reset_v1"
GENERATION = "localResetGenerationV1"
RETIRED = ("collectionRewardOperationsV1", "paidBoosterOperationsV1", "nationalPowerOperationsV1",
           "localMigrationUndoneV1", "navigatorRentalUndoneV1")
CHECKPOINTS = frozenset("local_character_debug_v1 local_collection_reward_v1 local_equip_debug_v1 "
    "local_gigantic_v1 local_inventory_debug_v1 local_lottery_debug_v1 local_migration_v1 "
    "local_national_power_v1 local_navigator_v1 local_paid_booster_v1 local_production_debug_v1 "
    "local_raid_debug_v1 local_state_debug_v1 local_cog_login_v1".split())
# Role reset does not reopen account-level rewards or invalidate a published code.
PERMANENT_CODES = {invitations.OWNER, invitations.CODE, invitations.RECEIPT, invitations.QUOTA,
                   eventcodes.ACCOUNT, eventcodes.CODE}


def enabled(): return environment.identity().get("environment") == "local-test"
def content(row): return {k:v for k,v in row.items() if k != "_revision"}
def text(value): return value.decode("ascii") if isinstance(value,bytes) else value
def references(value,pid):
    if isinstance(value,dict):return pid in value or any(references(v,pid) for v in value.values())
    if isinstance(value,list):return any(references(v,pid) for v in value)
    return value == pid


@dataclass
class ResetUnit:
    players: dict
    records: dict


@contextmanager
def transaction():
    # This existing local database is small. Range locks also exclude new rows;
    # all normal player/shared transactions use this same player-first order.
    with db.connection() as con, con.cursor() as cur:
        cur.execute("SELECT player_id,state_json FROM players ORDER BY player_id FOR UPDATE")
        rows=cur.fetchall()
        if len(rows)>32: raise ValueError("local reset supports at most 32 existing roles")
        players={r["player_id"]:json.loads(r["state_json"]) for r in rows}
        cur.execute("SELECT namespace,record_key,state_json,revision FROM shared_records ORDER BY namespace,record_key FOR UPDATE")
        rows=cur.fetchall()
        if len(rows)>256: raise ValueError("local reset shared-record bound exceeded")
        records={(text(r["namespace"]),text(r["record_key"])):json.loads(r["state_json"]) if r["state_json"] else None for r in rows}
        unit=ResetUnit(players,records); before=deepcopy(unit)
        yield unit
        if set(unit.players)!=set(before.players):raise ValueError("reset cannot create/remove accounts or roles")
        for pid,value in unit.players.items():
            original=before.players[pid]
            if value==original:continue
            if value["entity"]["playerId"]!=pid or value.get("_revision",0)!=original.get("_revision",0):
                raise ValueError("reset identity/revision mismatch")
            value["_revision"]=original.get("_revision",0)+1
            cur.execute("UPDATE players SET state_json=%s,updated_at=%s WHERE player_id=%s",(json.dumps(value),time.time(),pid))
        for key,value in unit.records.items():
            original=before.records.get(key)
            if value==original:continue
            if not isinstance(value,dict):raise ValueError("retain reset record tombstones")
            value["_revision"]=(original or {}).get("_revision",0)+1
            cur.execute("INSERT INTO shared_records (namespace,record_key,state_json,revision,updated_at) VALUES (%s,%s,%s,%s,%s) "
                        "ON DUPLICATE KEY UPDATE state_json=VALUES(state_json),revision=VALUES(revision),updated_at=VALUES(updated_at)",
                        (*key,json.dumps(value),value["_revision"],time.time()))


class LocalPlayerReset:
    def __init__(self,game):self.game=game
    def register(self,registry):
        if enabled():registry.register(API,self.request)

    def fresh(self,pid,old):
        # Same existing factory used by auth/createPlayer; starting values are
        # read from installed tables, not invented in the debug endpoint.
        new=self.game._create_player(pid,username=old["entity"]["username"],country=old["entity"]["country"])
        high=max([integer(old.get(decks.CHARACTER_DEBUG_HIGH_WATER,0)),
                  *(int(k) for k in old.get("characters",{})),*(int(k) for k in old.get("storedCharacters",{}))])
        mapping={key:str(integer(high+i,1)) for i,key in enumerate(new["characters"],1)}
        new["characters"]={mapping[k]:v for k,v in new["characters"].items()}
        for kind in decks.KINDS:
            for deck in new["decks"].get(kind,{}).values():
                deck["ids"]={k:float(mapping[decks.character_id(v)]) if v!="empty" else v for k,v in deck["ids"].items()}
        if new["decks"].get("avatar"):
            new["decks"]["avatar"]["id"]=float(mapping[decks.character_id(new["decks"]["avatar"]["id"])])
        new[decks.CHARACTER_DEBUG_HIGH_WATER]=max([high,*(int(k) for k in new["characters"])])
        new[EQUIP_HIGH_WATER]=max([integer(old.get(EQUIP_HIGH_WATER,0)),*(int(k) for k in old.get("equips",{}))])
        new["counters"]["nextBuildingId"]=max(integer(old.get("counters",{}).get("nextBuildingId",1),1),
                                               max([0,*(int(k) for k in old.get("buildings",{}))])+1)
        new[GENERATION]=integer(old.get(GENERATION,0))+1
        for field in RETIRED:
            if field in old:
                new[field]=deepcopy(old[field])
                if isinstance(new[field],dict):
                    for operation in new[field].values():
                        if isinstance(operation,dict) and "status" in operation:operation["status"]="undone"
        # Retire pending parcels while preserving issuance provenance and all
        # consumed IDs: an old issuance retry cannot resurrect a reward.
        if "socialInbox" in old:
            inbox=deepcopy(old["socialInbox"])
            inbox["resolved"].update({key:True for key in inbox["pending"]});inbox["pending"]={}
            new["socialInbox"]=inbox
        if "socialInboxIssuances" in old:new["socialInboxIssuances"]=deepcopy(old["socialInboxIssuances"])
        # A local role rebuild must never erase real story first-clear/component
        # provenance and make the same account eligible for another issuance.
        from app.business.story_quest import KEY as STORY_LEDGER
        from app.business.story_rewards import LEDGER as STORY_REWARDS
        if STORY_LEDGER in old:new[STORY_LEDGER]=deepcopy(old[STORY_LEDGER])
        if STORY_REWARDS in old:new[STORY_REWARDS]=deepcopy(old[STORY_REWARDS])
        from app.business.story_completion_facts import KEY as STORY_FACTS
        from app.business.story_tutorial import StoryTutorial
        if STORY_FACTS in old:new[STORY_FACTS]=deepcopy(old[STORY_FACTS])
        # Preserve recognized legacy 0..5 prefixes too: a rebuild must not make
        # their already-issued road rewards eligible for a second grant.
        if StoryTutorial.life(old) or StoryTutorial.unfinished(old):new["adventureV1"]=deepcopy(old["adventureV1"])
        new["_revision"]=old.get("_revision",0)
        return new

    def request(self,params,session):
        from app.business.local_compat.local_state_debug import differences
        try:
            pid=(session or {}).get("playerId")
            if not enabled() or not pid:raise ValueError("authenticated local role required")
            if params.get("isCreatePlayer") is not True:raise ValueError("only the original isCreatePlayer=true branch is supported")
            operation=params.get("operationId")
            if not isinstance(operation,str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,128}",operation):
                raise ValueError("reset requires stable per-click operationId")
            key=(NAMESPACE,pid)
            with transaction() as unit:
                old=unit.players[pid];receipt=unit.records.get(key) or {"_revision":0,"operations":{}}
                if operation in receipt["operations"]:
                    if receipt["operations"][operation]!="applied":raise ValueError("reset intent already undone")
                    return response_shapes.success(API,{})
                if receipt.get("active"):raise ValueError("restore the previous reset first")
                for record_key,record in unit.records.items():
                    if not record or record_key==key:continue
                    related=record_key[1]==pid or references(record,pid)
                    if (related and record.get("active")) or (record_key==("local_turf_campaign_v1","active") and record.get("eventId")):
                        raise ValueError("restore/close active local scenarios before resetting")
                    if related and record_key[0] not in CHECKPOINTS|PERMANENT_CODES|{"local_turf_campaign_v1",NAMESPACE}:
                        raise ValueError("unsupported shared reference: "+record_key[0])
                before=deepcopy(unit.players);unit.players[pid]=self.fresh(pid,old)
                for other,player in unit.players.items():
                    if other==pid:continue
                    removed=False
                    for field in ("friends","socialOffers"):
                        removed=player.get(field,{}).pop(pid,None) is not None or removed
                    if removed:player.setdefault("socialRemovals",{})[pid]="dissolved"
                shared=[]
                for record_key,record in list(unit.records.items()):
                    if record and record_key[0] in CHECKPOINTS and (record_key[1]==pid or record.get("owner")==pid):
                        tombstone={"_revision":record.get("_revision",0),"active":False,"resetGeneration":unit.players[pid][GENERATION]}
                        if "operations" in record:tombstone["operations"]=deepcopy(record["operations"])
                        shared.append({"key":list(record_key),"before":deepcopy(record),"after":deepcopy(tombstone)})
                        unit.records[record_key]=tombstone
                receipt.update(active=True,players={p:list(differences(before[p],v)) for p,v in unit.players.items() if before[p]!=v},shared=shared)
                receipt["operations"][operation]="applied";receipt["operation"]=operation
                unit.records[key]=receipt
        except (ValueError,KeyError) as exc:
            return self.game._failure(API,str(exc))
        return response_shapes.success(API,{})

    def view(self,pid):
        if not enabled():raise ValueError("local-test required")
        with transaction() as unit:
            receipt=unit.records.get((NAMESPACE,pid)) or {}
            return {"active":bool(receipt.get("active")),"players":len(receipt.get("players",{})),"shared":len(receipt.get("shared",[]))}

    def restore(self,pid):
        from app.business.local_compat.local_state_debug import apply_inverse
        if not enabled():raise ValueError("local-test required")
        with transaction() as unit:
            receipt=unit.records.get((NAMESPACE,pid))
            if not receipt or not receipt.get("active"):raise ValueError("no active reset")
            for shared in receipt["shared"]:
                key=tuple(shared["key"]);current=unit.records.get(key)
                if not current or content(current)!=content(shared["after"]):raise ValueError("shared reference changed; reset retained")
            for who,changes in receipt["players"].items():
                # Issued instance IDs are never recycled, even after rollback.
                keep={(decks.CHARACTER_DEBUG_HIGH_WATER,),(EQUIP_HIGH_WATER,),("counters","nextBuildingId"),(GENERATION,)} if who==pid else set()
                apply_inverse(unit.players[who],[c for c in changes if tuple(c["path"]) not in keep])
            for shared in receipt["shared"]:
                key=tuple(shared["key"]);value=deepcopy(shared["before"])
                value["_revision"]=unit.records[key].get("_revision",0);unit.records[key]=value
            receipt.update(active=False,players={},shared=[])
            receipt["operations"][receipt["operation"]]="undone"
