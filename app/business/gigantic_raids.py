"""Scheduled giant raids. PC wire evidence and local policies: gigantic-gameplay.md.

The country boss, actor inventory, scores and immutable operation receipts share
one transaction. Reads never mint rewards. Activity times and interpolation /
damage-proportional rewards are explicit operator rules, not original formulas.
"""
from collections import Counter
from contextlib import nullcontext
from copy import deepcopy
from functools import partial
from random import Random
from secrets import randbits
import hashlib
import json
import os
from pathlib import Path
from time import time
from typing import Any, Callable

from app import state
from app.business import response_shapes
from app.business.action_points import sync_action_point_timers
from app.business.combat_rules import Fighter, SkillBattleMode
from app.business.collection_rewards import CollectionServices
from app.business.gigantic_schedule import GiganticSchedule, Window, event_window, event_order
from app.business import gigantic_eligibility
from app.business.gigantic_reward_tables import freeze_tables, original_table
from app.business.mission_chain import UNLOCK_BITS
from app.business.placeholders import make_handler
from app.business.card_issuance import CardChannel, CardIssuance
from app.business.player_services import integer
from app.business.raid_battles import RaidBattles, PURPLE_SOUL
from app.business.reward_delivery import grant_or_parcel
from app.business.rpc_identity import operation_id
from app.business.trophy_rewards import grant_trophy, inventory_status, trophy_result
from app.business.vs_combat import VsFormation
from app.minijson import parse_json_document
from app.tables import MissingTableError, TableError, UnknownTableError

KEY = ("gigantic_raids_v1", "events")
LEDGER = "giganticRaidsV1"
PREFIX = "giganticRaidBoss/"
ENTRY = PREFIX+"entryGiganticRaidBoss"
READ = PREFIX+"getGiganticRaidBossInformation"
BATTLE_RESULT = PREFIX+"getGiganticRaidBossBattleResult"
EVENT_RESULT = PREFIX+"getGiganticRaidBossEventResult"
EXECUTE = "battle/executeBattle"
TYPE = "GIGANTIC_RAIDBOSS_BATTLE"
POLICY = "gigantic-v1: country boss; linear phase stats; actual-damage proportional points/souls; chain expiry from defines"


class GiganticRaids(RaidBattles, VsFormation):
    combat_mode = SkillBattleMode.GIGANTIC_RAID_BOSS

    def __init__(self, service: Any, *, clock: Callable[[], float]=time,
                 atomic: Callable[..., Any] | None=None, schedule: GiganticSchedule | None=None,
                 snapshot: Callable[..., Any] | None=None) -> None:
        super().__init__(service, clock=clock, atomic=atomic)
        self.schedule = schedule or GiganticSchedule()
        self.snapshot = snapshot or (atomic if atomic is not None else state.snapshot)

    def settle_due(self, event_id: str | None = None, *, atomic=None) -> dict:
        from app.business.gigantic_settlement import GiganticSettlement
        return GiganticSettlement(self, atomic=atomic).run(event_id)

    def register(self, registry: Any) -> None:
        for api, action, selector in (
            ("common/getEventStatuses", self.statuses, lambda p:True),
            (EXECUTE, self.attack, lambda p:isinstance(p.get("battleInformation"),dict)
             and p["battleInformation"].get("battleType")==TYPE),
            ("trophy/getTrophyProgress", self.progress, lambda p:p.get("access")=="giganticRaidBoss"),
            ("trophy/completeTrophy", self.claim_target, lambda p:p.get("access")=="giganticRaidBoss"),
        ):
            previous = registry._handlers.get(api, make_handler(api))
            registry.register(api, self.delegate_giant(api, action, selector, previous))
        for api, action in ((ENTRY,self.enter),(READ,self.information),
                            (BATTLE_RESULT,self.battle_result),(EVENT_RESULT,self.event_result)):
            registry.register(api, partial(self.call_giant, api, action))
        for name in ("getBriefOfGiganticRaidBoss", "getBriefOfMaxDamageInGiganticRaidBoss",
                     "getBriefOfGiganticRaidBossDaily", "getBriefOfCountriesInGiganticRaidBoss",
                     "getRankersInGiganticRaidBoss", "getRankersOfCountriesInGiganticRaidBoss",
                     "getRankersOfMaxDamageInGiganticRaidBoss"):
            api = "ranking/"+name
            registry.register(api, partial(self.call_giant, api, partial(self.ranking, api=api)))

    def delegate_giant(self, api: str, action: Callable, selector: Callable, previous: Callable) -> Callable:
        def handler(params: dict, session: dict | None) -> dict:
            return self.call_giant(api,action,params,session) if selector(params) else previous(params,session)
        return handler

    @staticmethod
    def actor_ledger(player: dict) -> dict:
        return player.setdefault(LEDGER, {"events":{}, "operations":{}})

    @staticmethod
    def actor_view(player: dict) -> dict:
        return player.get(LEDGER, {"events": {}, "operations": {}})

    def call_giant(self, api: str, action: Callable, params: dict, session: dict | None) -> dict:
        actor = self.service._player_id(session)
        if not actor:
            return self.service._failure(api,"authentication required")
        try:
            target = getattr(action, "func", action)
            readonly = getattr(target, "__name__", "") in {
                "statuses", "information", "battle_result", "progress", "ranking", "event_result"}
            lock = getattr(self.service,"_lock_for",lambda _:nullcontext())(actor)
            with lock, (self.snapshot if readonly else self.atomic)(player_ids=(actor,), shared_keys=(KEY,)) as unit:
                player = deepcopy(unit.players[actor]) if readonly else unit.players[actor]
                if not readonly:
                    player.update(self.service._prepare_state(player,actor))
                if not player.get("entity",{}).get("created"):
                    raise ValueError("player creation required")
                now = int(self.clock())
                store = (deepcopy(unit.records[KEY]) if readonly else unit.records[KEY]) or {"_revision":0,"events":{}}
                result = action(player,params,store=store,now=now)
                if not readonly:
                    unit.records[KEY] = store
                    sync_action_point_timers(player, now=now)
            return response_shapes.success(api,result)
        except (ValueError,state.StateConflictError) as exc:
            failure = self.service._failure(api, str(exc))
            if api in (ENTRY, READ) and failure.get("recoverable") is True:
                # Refused scene replies must not look like a playable boss.
                return response_shapes.success(api, dict(succeeded=False, recoverable=True,
                    errorCode=failure["errorCode"], message=failure["message"], sceneExit="politic"))
            return failure

    def current_window(self, store: dict, now: int) -> Window | None:
        return self.schedule.current_window(store, now)

    def window(self, params: dict, now: int, store: dict, *, historical: bool=False) -> Window:
        if historical and params.get("eventId"):
            event = store["events"].get(str(params["eventId"]))
            if event and now >= event.get("close", now+1):
                return event_window(event)
        window = self.current_window(store, now)
        if not window or (params.get("eventId") is not None and str(params["eventId"])!=window.id):
            raise ValueError("gigantic activity unavailable or changed; refresh")
        return window

    def statuses(self, player: dict, params: dict, *, store: dict, now: int) -> dict:
        w = self.current_window(store, now)
        if not w:
            return {}
        mine = self.actor_view(player)["events"].get(w.id)
        status = w.status(now)
        if not mine:
            if status != "open" or now >= w.end - 10:
                return {}
            unlocked, first_entry_bits = self.admission_permission(player, w)
            if not unlocked and first_entry_bits is None:
                return {}
        return {"giganticRaidBoss":dict(status=status, isEntry=bool(mine),
            startTime=float(w.start),endTime=float(w.end),closeTime=float(w.close),resultCloseTime=float(w.result_close),eventId=w.id)}

    def event(self, store: dict, w: Window, *, create: bool=False) -> dict | None:
        event = store["events"].get(w.id)
        if event is None and create:
            row = deepcopy(self.definition("giganticRaidBoss",w.boss))
            event = store["events"][w.id] = dict(id=w.id,start=w.start,end=w.end,close=w.close,
                resultClose=w.result_close,definition=row,policy=POLICY,
                chainTTL=integer(self.definition("defines","gigantic_chain_expire_time")["value"],1),countries={})
            event["rewardTables"] = freeze_tables()
            store["sequence"] = store.get("sequence", 0) + 1
            event.update(sequence=store["sequence"], source=w.source)
        return event

    def enter(self, player: dict, params: dict, *, store: dict, now: int) -> dict:
        w = self.window(params,now,store)
        if now>=w.end-10:
            raise ValueError("gigantic admission closed")
        self.require_unlocked(player, window=w, now=now, awaken=True)
        country = str(player["entity"]["country"])
        previous = self.actor_ledger(player)["events"].get(w.id)
        if previous and previous["country"]!=country:
            raise ValueError("gigantic enrollment country changed")
        event = self.event(store,w,create=True)
        row = event["definition"]
        event["countries"].setdefault(country,dict(phase=1,hp=integer(row["minHp"],1,2**53-1),
            chain=0,chainUntil=0,members={},logs=[],lucky=[]))
        member = event["countries"][country]["members"].setdefault(player["entity"]["playerId"],
            dict(username=player["entity"]["username"],country=country,attacks=0,damage=0,
                 maxDamage=0,points=0,contribution=0,phases=[],lastBattle=None))
        self.actor_ledger(player)["events"].setdefault(w.id,dict(country=country,claims={},points=0))
        return {"eventId":w.id}

    def context(self, player: dict, params: dict, store: dict, now: int, *, historical: bool=False) -> tuple[Window, dict, dict, dict, dict]:
        w = self.window(params,now,store,historical=historical)
        mine = self.actor_view(player)["events"].get(w.id)
        if not mine:
            raise ValueError("gigantic enrollment required")
        event = self.event(store,w)
        if not event or (mine["country"]!=str(player["entity"]["country"])
                         and not (historical and now>=w.close)):
            raise ValueError("gigantic enrollment country changed")
        boss = event["countries"][mine["country"]]
        return w,event,boss,boss["members"][player["entity"]["playerId"]],mine

    def information(self, player: dict, params: dict, *, store: dict, now: int) -> dict:
        w,event,boss,member,mine = self.context(player,params,store,now,historical=True)
        if not params.get("eventId") and now >= w.end - 10:
            raise ValueError("gigantic battle period closed")
        if params.get("buildingTypeId") not in (None,"","none"):
            raise ValueError("no stub response: gigantic cannon rules not implemented")
        remaining = max(0,boss["chainUntil"]-now)
        row = event["definition"]
        costs = row["cost"] if member["attacks"] else row["firstCost"]
        ranked = self.ranked(event,"contribution",country=mine["country"])
        rank = next((r["rank"] for r in ranked if r["playerId"]==player["entity"]["playerId"]),-1)
        counts = sorted(integer(r["count"],1) for r in self.table("giganticLuckyCount").values())
        maximum = self.scaled(row,"Hp",boss["phase"])
        return dict(eventId=w.id,monsterId=row["id"],phase=boss["phase"],chain=boss["chain"] if remaining else 0,
            chainTimeLeft=float(remaining) if remaining else -1.0,hp=float(maximum),damage=float(maximum-boss["hp"]),
            personalDamage=float(member["damage"]),
            endTime=float(w.end),attackList={str(i):r for i,r in enumerate(reversed(boss["logs"][-20:]))},
            needPoint={str(i):cost for i,cost in enumerate(costs)},punishPoint=mine["points"],
            contributePoint=member["contribution"],contributeRank=rank,
            nextLuckyCount=next((n for n in counts if n>(boss["chain"] if remaining else 0)),0),
            newestLuckyPlayer=boss["lucky"][-1]["username"] if boss["lucky"] else "",
            giganticRaidBossPoint=self.progress_for(mine)["giganticRaidBossPoint"])

    def formation(self, player: dict, kind: str="quest", index: int=0, side: str="attacker") -> tuple[list[Fighter], dict]:
        return VsFormation.formation(self,player,kind,index,side)

    def scaled(self, row: dict, field: str, level: int) -> int:
        # Local policy: interpolate original min/max over the configured phases.
        low,high = row["min"+field],row["max"+field]
        return int(low+(high-low)*(level-1)//max(1,row["phase"]-1))

    def boss_info(self, row: dict, current: dict, now: int) -> dict:
        return {"maxHp":self.scaled(row,"Hp",current["level"])}

    @staticmethod
    def signature(kind: str, params: dict) -> str:
        return hashlib.sha256(json.dumps([kind,{k:v for k,v in params.items() if k not in ("operationId","token")}],
            sort_keys=True,separators=(",",":")).encode()).hexdigest()

    def receipt(self, player: dict, kind: str, params: dict) -> tuple[str, str, dict | None]:
        operation = operation_id(params.get("operationId"))
        signature = self.signature(kind,params)
        saved = self.actor_view(player)["operations"].get(operation)
        if saved:
            if saved.get("undone") or saved["signature"]!=signature:
                raise ValueError("gigantic operation conflict or undone")
            return operation,signature,deepcopy(saved["result"])
        return operation,signature,None

    def remember(self, player: dict, operation: str, signature: str, result: dict, period: str) -> None:
        self.actor_ledger(player)["operations"][operation] = dict(signature=signature,result=deepcopy(result),eventId=period)

    def admission_permission(self, player: dict, window: Window | None) -> tuple[bool, int | None]:
        """Read the unlock and the mission bits available for a first enrollment."""
        # Real accounts derive this permission from mission states. An absent
        # permission model is the historical minimal-fixture compatibility edge.
        if "missions" in player and callable(getattr(self.service, "_unlock_bits", None)):
            bits = self.service._unlock_bits(player)
            if bits & UNLOCK_BITS["unlockGiganticRaidBoss"]:
                return True, None
            if not window or not gigantic_eligibility.compatible(player, bits):
                return False, None
            proofs = self.actor_view(player).get("eligibility", {})
            if window.id not in proofs:
                return False, bits
            proof = proofs[window.id]
            return bool(proof and proof.get("policy") == gigantic_eligibility.POLICY
                        and proof.get("playerId") == player["entity"]["playerId"]
                        and proof.get("eventId") == window.id), None
        if "unlockBits" in player:
            return bool(integer(player["unlockBits"]) & UNLOCK_BITS["unlockGiganticRaidBoss"]), None
        if isinstance(player.get("unlocks"), dict):
            return player["unlocks"].get("unlockGiganticRaidBoss") in (True, 1), None
        return True, None

    def require_unlocked(self, player: dict, *, window: Window | None=None,
                         now: int=0, awaken: bool=False) -> None:
        unlocked, first_entry_bits = self.admission_permission(player, window)
        if unlocked:
            return
        if first_entry_bits is not None and awaken and window and window.status(now) == "open":
            gigantic_eligibility.awaken(player, event_id=window.id, now=now, derived_bits=first_entry_bits)
            return
        raise ValueError("gigantic raid requires unlockGiganticRaidBoss")

    def extra_table(self, name: str) -> dict:
        """Read optional original data without extending the shared manifest.

        reward15 is absent from the PC accessor manifest. Prefer a future
        catalog entry; otherwise use its normal overlay/table directory, or the
        explicit read-only ONISOUL_GIGANTIC_REWARD_TABLE file. Never substitute
        invented items. Invalid installed data must fail rather than disappear.
        """
        configured = os.environ.get("ONISOUL_GIGANTIC_REWARD_TABLE") if name == "reward15_gigantic" else None
        if configured:
            candidates = [Path(configured)]
        else:
            try:
                return self.service.catalog.load(name)
            except (KeyError, MissingTableError, UnknownTableError):
                pass
            except TableError as exc:
                raise ValueError("invalid gigantic reward table: " + name) from exc
            candidates = [Path(root) / (name + ".json") for root in
                          (getattr(self.service.catalog, "overlay_dir", None),
                           getattr(self.service.catalog, "table_dir", None)) if root is not None]
        for path in candidates:
            if not path.is_file():
                if configured:
                    raise ValueError("configured gigantic reward table is missing")
                continue
            try:
                document = parse_json_document(path.read_bytes())
                rows = document[name]
                if not isinstance(rows, dict):
                    raise ValueError("invalid gigantic reward table root")
                return rows
            except (OSError, KeyError, TypeError, ValueError) as exc:
                raise ValueError("invalid gigantic reward table: " + name) from exc
        return original_table(name)

    def participation_tier(self, phase: int) -> dict | None:
        # PC accessor: lower inclusive, upper exclusive; -1 is unbounded.
        matches = [dict(row, id=row.get("id", key)) for key, row in
                   self.extra_table("giganticParticipationReward").items()
                   if (row["range"][0] == -1 or row["range"][0] <= phase)
                   and (row["range"][1] == -1 or phase < row["range"][1])]
        if len(matches) > 1:
            raise ValueError("overlapping gigantic participation ranges")
        return matches[0] if matches else None

    def extra_rewards(self, player: dict, *, period: str, phase: int, chain: int,
                      lucky: list[dict], operation: str, damage: int, now: int) -> tuple[dict, dict]:
        """Per-operation lucky / per-participated-phase receipts, one atomic save.

        Participation timing is an explicit local policy: first damaging attack
        in a phase, once per actor/event/phase, priced by the original phase
        range. PC proves the phase ranges, not the retired server's grant time.
        Pending references automatically resolve on the next new attack after
        the original pool is installed; reads and immutable replays never grant.
        """
        receipts = self.actor_ledger(player)["events"][period].setdefault("extraRewards", {})
        tier = self.participation_tier(phase) if damage else None
        reached = [("lucky:" + operation + (":" + str(row["count"]) if i else ""),
                    "luckyCount", row, row.get("reward"), row["count"]) for i, row in enumerate(lucky)]
        if tier is not None:
            reached.append(("participation:" + str(phase), "participation", tier, tier.get("rewardId"), chain))
        for key, kind, row, reward, count in reached:
            receipts.setdefault(key, dict(kind=kind, tierId=row.get("id", "count_" + str(count)),
                phase=phase, chain=count, source=deepcopy(row), rewardId=reward or "",
                operationId=operation, status="pending" if reward else "noItemReference"))
        pool = self.extra_table("reward15_gigantic") if any(r["status"] == "pending" for r in receipts.values()) else {}
        awarded, deferred = Counter(), Counter()
        for key in list(receipts):
            receipt = self.actor_ledger(player)["events"][period]["extraRewards"][key]
            if receipt["status"] != "pending" or receipt["rewardId"] not in pool:
                continue
            definition = deepcopy(pool[receipt["rewardId"]])
            # All 65 participation and 46 lucky source rows use independent,
            # guaranteed slots. Reject unsupported odds instead of turning a
            # percentage slot into a guaranteed weighted group.
            for index in range(1, 11):
                if definition.get("itemId" + str(index)) in (None, "", "none"):
                    continue
                if definition.get("group" + str(index)) == "none":
                    if (definition.get(f"ratio{index}min"), definition.get(f"ratio{index}max")) != (100, 100):
                        raise ValueError("unsupported gigantic independent reward probability")
                    definition["group" + str(index)] = "fixed_slot_" + str(index)
            rng = Random("gigantic-extra-v1:" + period + ":" + player["entity"]["playerId"] + ":" + key)
            rewards = CollectionServices(self.service, random_number=rng.randrange).reward(
                receipt["rewardId"], player["entity"]["country"], table="reward15_gigantic", definition=definition)
            overflow = grant_or_parcel(self.service, player, rewards,
                issuance_id="gigantic-extra:" + period + ":" + key,
                authority="gigantic", reference=receipt["rewardId"], created_time=now,
                card_issuance=CardIssuance(CardChannel.GIGANTIC, period + ":" + receipt["rewardId"]))
            # Delivery replaces player contents; never mutate a detached receipt.
            receipt = self.actor_ledger(player)["events"][period]["extraRewards"][key]
            receipt.update(status="issued", reward=deepcopy(rewards), toInbox=deepcopy(overflow),
                settledBy=operation, rewardSource=deepcopy(pool[receipt["rewardId"]]))
            awarded.update(rewards)
            deferred.update(overflow)
        return dict(awarded), dict(deferred)

    def attack(self, player: dict, params: dict, *, store: dict, now: int) -> dict:
        operation,signature,saved = self.receipt(player,"attack",params)
        if saved is not None:
            saved["inventoryStatus"] = inventory_status(player)
            return saved
        info = params.get("battleInformation",{})
        w,event,boss,member,mine = self.context(player,info,store,now)
        self.require_unlocked(player, window=w, now=now)
        if not info.get("eventId"):
            raise ValueError("gigantic attack requires eventId")
        if now>=w.end-10 or not boss["hp"]:
            raise ValueError("gigantic attacks closed")
        if info.get("buildingId") not in (None,"","none"):
            raise ValueError("no stub response: gigantic cannon rules not implemented")
        if integer(info.get("requestPhase"),1)!=boss["phase"]:
            return {"warning":"gigantic phase changed; refresh"}
        difficulty = integer(info.get("difficulty",2),0,2)
        if difficulty==0 and player["entity"].get("level",1)<20:
            raise ValueError("gigantic hard difficulty requires level 20")
        row = deepcopy(event["definition"])
        cost = integer((row["cost"] if member["attacks"] else row["firstCost"])[difficulty])
        if player["actionPoints"]["battlePoint"]["point"]<cost:
            raise ValueError("not enough battle points")
        # Difficulty affects actual combat stats; never an invented result feed.
        from fractions import Fraction
        enemy = Fraction(str(row["enemyAttack"][difficulty]))
        for stat in ("minAtk","maxAtk"):
            row[stat] = int(row[stat]*enemy)
        row["_playerCoef"] = row["playerAttack"][difficulty]
        current = dict(level=boss["phase"],hp=boss["hp"])
        feed,remaining = self.resolve(player,current,row,now,Random(randbits(128)))
        damage = current["hp"]-remaining
        used = Counter(feed["information"]["battle"]["usedTactics"]["attacker"].values())
        if any(player.get("tactics",{}).get(code,{}).get("amount",0)<n for code,n in used.items()):
            raise ValueError("not enough copies of a used tactic")
        maximum = self.scaled(row,"Hp",boss["phase"])
        pools = {key:self.scaled(dict(row, minPool=row[key][0], maxPool=row[key][1]),"Pool",boss["phase"])
                 for key in ("punishPoint","soul")}
        points = max(1,pools["punishPoint"]*damage//maximum) if damage else 0
        souls = max(1,pools["soul"]*damage//maximum) if damage else 0
        previous_chain = boss["chain"] if boss["chainUntil"] > now else 0
        chain = previous_chain + 1 + feed.pop("_chainBonus", 0)
        lucky = sorted((dict(r, id=r.get("id", key)) for key, r in self.table("giganticLuckyCount").items()
                        if previous_chain < r["count"] <= chain), key=lambda row: row["count"])
        bonus = sum(integer(row["contributePoint"]) for row in lucky)
        extra, extra_deferred = self.extra_rewards(player, period=w.id, phase=boss["phase"],
            chain=chain, lucky=lucky, operation=operation, damage=damage, now=now)
        from app.business.gigantic_battle_rewards import grant_basic
        basic, basic_deferred = grant_basic(self, player, event, row, difficulty, operation, now)
        rewards = {PURPLE_SOUL:souls} if souls else {}
        deferred = grant_or_parcel(self.service,player,rewards,issuance_id="gigantic:"+operation,
            authority="gigantic",reference=w.id,created_time=now,
            card_issuance=CardIssuance(CardChannel.GIGANTIC, w.id)) if rewards else {}
        rewards = dict(Counter(rewards) + Counter(basic))
        deferred = dict(Counter(deferred) + Counter(basic_deferred))
        # Delivery can replace the actor dict; reacquire ledger references.
        mine = self.actor_ledger(player)["events"][w.id]
        player["actionPoints"]["battlePoint"]["point"]-=cost
        for code,count in used.items():
            player["tactics"][code]["amount"]-=count
        member.update(attacks=member["attacks"]+1,damage=member["damage"]+damage,
            maxDamage=max(member["maxDamage"],damage),points=member["points"]+points,
            contribution=member["contribution"]+points+bonus,lastBattle=operation)
        mine["points"]+=points
        if boss["phase"] not in member["phases"]:
            member["phases"].append(boss["phase"])
        boss.update(hp=remaining,chain=chain,chainUntil=now+event["chainTTL"])
        for milestone in lucky:
            if milestone.get("isRecord", 1):
                boss["lucky"].append(dict(username=member["username"], count=milestone["count"],
                                          phase=boss["phase"], operationId=operation))
        killed = remaining==0
        phase = boss["phase"]
        if killed and phase<row["phase"]:
            boss["phase"]+=1
            boss["hp"]=self.scaled(row,"Hp",boss["phase"])
            boss.update(chain=0,chainUntil=0)
        boss["logs"].append(dict(playerName=member["username"],damage=float(damage),time=float(now),chain=chain,punish=killed))
        boss["logs"] = boss["logs"][-100:]
        additional = dict(chain=chain,contributePoint=points+bonus,punishPoint=points,
            chainBonus={str(i): row["count"] for i, row in enumerate(lucky)},
            chainId={str(i): row["id"] for i, row in enumerate(lucky)},
            bonusContributePoint={str(i): integer(row["contributePoint"]) for i, row in enumerate(lucky)},
            reward=extra,toInbox=extra_deferred)
        feed["giganticResult"] = dict(chain=chain,damage=float(damage),phase=phase,
            winner="attacker" if killed else "defender")
        feed["additionalResult"] = additional
        feed["result"].update(payment=rewards,toInbox=deferred)
        result = dict(feed,eventId=w.id,operationId=operation,inventoryStatus=inventory_status(player))
        self.remember(player,operation,signature,result,w.id)
        return result

    def prepare_fighters(self, fighters: list[Fighter], row: dict) -> None:
        # Request-local fighters; no coefficient on the service singleton.
        from fractions import Fraction
        coef = Fraction(str(row.get("_playerCoef",1)))
        for fighter in fighters:
            fighter.stats["atk"] = int(fighter.stats["atk"]*coef)

    def battle_result(self, player: dict, params: dict, *, store: dict, now: int) -> dict:
        operation = params.get("operationId")
        if operation is not None:
            operation_id(operation)
        if not operation:
            _,_,_,member,_ = self.context(player,params,store,now)
            operation = member["lastBattle"]
        saved = self.actor_view(player)["operations"].get(operation)
        if not saved or saved.get("undone") or "additionalResult" not in saved["result"]:
            raise ValueError("committed gigantic battle required")
        return deepcopy(saved["result"]["additionalResult"])

    def trophy_rules(self) -> list[dict]:
        return sorted(self.table("giganticRaidBoss_trophy").values(),key=lambda r:integer(r["clearAmount"],1))

    def progress_for(self, mine: dict) -> dict:
        rules = self.trophy_rules()
        for level,row in enumerate(rules,1):
            if row["id"] not in mine["claims"]:
                return {"giganticRaidBossPoint":dict(level=level,status="complete" if mine["points"]>=row["clearAmount"] else "accept")}
        return {"giganticRaidBossPoint":dict(level=len(rules),status="lock")}

    def progress(self, player: dict, params: dict, *, store: dict, now: int) -> dict:
        return self.progress_for(self.context(player,params,store,now,historical=True)[4])

    def claim_target(self, player: dict, params: dict, *, store: dict, now: int) -> dict:
        operation,signature,saved = self.receipt(player,"target",params)
        if saved is not None:
            w = self.current_window(store, now)
            mine = self.actor_ledger(player)["events"].get(w.id if w else "", {"claims":{},"points":0})
            return trophy_result(player,saved,self.progress_for(mine))
        if params.get("category")!="giganticRaidBossPoint":
            raise ValueError("invalid gigantic trophy category")
        w,_,_,_,mine = self.context(player,params,store,now,historical=True)
        if params.get("eventId")!=w.id:
            raise ValueError("gigantic claim requires eventId")
        progress = self.progress_for(mine)["giganticRaidBossPoint"]
        if progress["status"]!="complete":
            raise ValueError("gigantic trophy target not met")
        rule = self.trophy_rules()[progress["level"]-1]
        rewards = self.target_reward(rule, mine["country"])
        reference = ":".join((w.id, "target", rule["id"], rule["clearReward"]))
        result = grant_trophy(self.service, player, rule, scope="giganticRaidBoss", period=w.id, now=now,
            rewards=rewards, card_issuance=CardIssuance(CardChannel.GIGANTIC, reference))
        mine = self.actor_ledger(player)["events"][w.id]
        mine["claims"][rule["id"]]=deepcopy(result)
        self.remember(player,operation,signature,result,w.id)
        return trophy_result(player,result,self.progress_for(mine))

    def target_reward(self, rule: dict, country: str, *, random_number=None, definition: dict | None=None) -> dict:
        definition = deepcopy(self.definition("reward06_trophy",rule["clearReward"]) if definition is None else definition)
        # Installed first-tier row has min=2/max=1 for this potion. Scoped
        # compatibility policy uses the displayed minimum, preserving raw data.
        if (rule["clearReward"]=="reward06_giganticRaidBossPoint_001"
                and definition.get("itemId2")=="item07_0040003"
                and (definition.get("count2min"),definition.get("count2max"))==(2,1)):
            definition["count2max"]=2
        # Earned historical rights keep their enrollment country after migration.
        resolver = CollectionServices(self.service, **({"random_number": random_number} if random_number else {}))
        return resolver.reward(rule["clearReward"],country,
            table="reward06_trophy",definition=definition)

    @staticmethod
    def ranked(event: dict, field: str, countries: bool=False, *, country: str | None=None) -> list[dict]:
        rows = []
        for nation,boss in event.get("settlement", event)["countries"].items():
            if not countries and country is not None and nation != country:
                continue
            if countries:
                rows.append(dict(country=nation,countryId=nation,score=sum(m[field] for m in boss["members"].values()
                    if m.get("attacks",0)>0 and m.get("damage",0)>0)))
            else:
                rows.extend(dict(playerId=pid,username=m["username"],country=nation,score=m[field])
                            for pid,m in boss["members"].items() if m.get("attacks",0)>0 and m.get("damage",0)>0)
        rows = [r for r in rows if r["score"]>0]
        rows.sort(key=lambda r:(-r["score"],r.get("playerId",r["country"])))
        previous,rank = None,0
        for index,row in enumerate(rows,1):
            if row["score"]!=previous:
                rank=index
            row["rank"],previous=rank,row["score"]
        return rows

    def ranking(self, player: dict, params: dict, *, store: dict, now: int, api: str) -> dict:
        w = self.current_window(store, now)
        opened = [e for e in store["events"].values() if e["start"]<=now]
        event = (self.event(store,w) if w else max(opened,key=event_order,default=None)) or {"countries":{}}
        cutoff = event_order(event) if "start" in event else (w.start if w else now+1, 2**53)
        past = [e for e in opened if event_order(e)<cutoff and (not w or e["id"] != w.id)]
        previous = max(past,key=event_order,default={"countries":{}})
        if params.get("term","current") not in ("current","last"):
            raise ValueError("term must be current or last")
        if params.get("term")=="last":
            event = previous
        countries = "Countries" in api
        score = "maxDamage" if "MaxDamage" in api else "contribution"
        country = str(player["entity"]["country"])
        scope = event.get("settlement", event).get("countries", {})
        country = next((c for c,b in scope.items() if player["entity"]["playerId"] in b["members"]), country)
        rows = self.ranked(event,score,countries,country=country)
        field = "country" if countries else "playerId"
        me = country if countries else player["entity"]["playerId"]
        mine = next((deepcopy(r) for r in rows if r[field]==me),dict(rank=-1))
        if "Brief" in api:
            prior_country = next((c for c,b in previous.get("countries", {}).items()
                if player["entity"]["playerId"] in b["members"]), country)
            last_me = prior_country if countries else me
            last = next((r["rank"] for r in self.ranked(previous,score,countries,country=prior_country) if r[field]==last_me),-1)
            return {"brief":dict(mine,lastRank=last)}
        start = integer(params.get("startIndex",0),0)
        end = integer(params.get("endIndex",params.get("stopIndex",start+9)),start,start+99)
        return dict(entries=len(rows),myRecord=mine,rankers={str(i):r for i,r in enumerate(rows[start:end+1])})

    def event_result(self, player: dict, params: dict, *, store: dict, now: int) -> dict:
        from app.business.gigantic_settlement import country_gains

        term = params.get("term","current")
        if term not in ("current","last"):
            raise ValueError("term must be current or last")
        if term=="last":
            current = self.current_window(store, now)
            eligible = [e for identity,e in store["events"].items() if e["close"]<=now
                        and (not current or identity != current.id)
                        and identity in self.actor_view(player)["events"]]
            if not eligible:
                raise ValueError("no previous gigantic participation")
            event = max(eligible,key=event_order)
            w = event_window(event)
            mine = self.actor_view(player)["events"][w.id]
            boss = event["countries"][mine["country"]]
        else:
            w,event,boss,_,mine = self.context(player,params,store,now,historical=True)
        if now<w.close:
            raise ValueError("gigantic result not yet available")
        def summary(field: str) -> dict:
            rows=self.ranked(event,field,country=mine["country"])
            convert=lambda r:dict(rank=r.get("rank",-1),name=r.get("username",""),value=r.get("score",0))
            return dict(top=convert(rows[0]) if rows else convert({}),
                self=convert(next((r for r in rows if r["playerId"]==player["entity"]["playerId"]),{})))
        lucky = event.get("settlement", event)["countries"][mine["country"]]["lucky"]
        # PC requires numeric chain keys and string names. Repeated counts keep
        # every winner, phase-labelled; structured records preserve exact order.
        lucky_map = {}
        for row in lucky:
            same = [r for r in lucky if r["count"] == row["count"]]
            lucky_map[str(row["count"])] = row["username"] if len(same)==1 else " / ".join(
                ("phase " + str(r["phase"]) + ": " if "phase" in r else "") + r["username"] for r in same)
        gain = next((g for g in country_gains(store, mine["country"], now) if g["eventId"] == w.id), None)
        return dict(schedule=dict(open=float(w.start),end=float(w.end)),country=mine["country"],
            punishPoint=mine["points"],countryRank=gain["rank"] if gain else -1,
            gainRatio=gain["gainPercent"] if gain else 0,damage=summary("maxDamage"),contribute=summary("contribution"),
            luckyCountList=lucky_map,luckyRecords=deepcopy(lucky),
            nationalPowerGain=gain if gain else dict(
                status="noRank" if "settlement" in event else "unsettled",active=False),
            settlement=deepcopy(mine.get("settlementReceipts", {})))
