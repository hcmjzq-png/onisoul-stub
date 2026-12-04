"""Local test Siege schedule, owned formations and atomic settlement."""
from collections import Counter
from copy import deepcopy
from functools import partial
from random import Random
from secrets import randbits, token_hex
from time import time
from uuid import uuid4

from app import environment, state
from app.business import response_shapes, siege_views as view
from app.business.combat_rules import SkillBattleMode
from app.business.decks import character_id
from app.business.mission_chain import UNLOCK_BITS
from app.business.placeholders import make_handler
from app.business.player_services import integer
from app.business.reward_delivery import grant_or_parcel
from app.business.trophy_rewards import grant_trophy
from app.business.vs_combat import VsFormation, duel_operation

ACTIVE = ("local_siege_v1", "active")
ACCESS = "siegeBattle"
CATEGORY = "siegeBattlePoint"
EXECUTE = "battle/executeBattle"
GET_STATUS = "siege/getSiegeStatus"
BLACK_SOUL = "item11_0001601"
BET_ITEMS = {"food": "item11_0000301", "wood": "item11_0000201", "iron": "item11_0000401"}
BATTLE_LIMIT = 20
WINDOW = 3 * 3600
RESULT_WINDOW = 24 * 3600
UNLOCK = UNLOCK_BITS["unlockSiege"]


def key_for(event_id: str) -> tuple[str, str]:
    return ACTIVE[0], event_id


def deck_index(role: str) -> int:
    return 0 if role == "attacker" else 1


class LocalSiege(VsFormation):
    def __init__(self, gameplay, *, clock=time, atomic=None, snapshot=None):
        super().__init__(gameplay)
        self.clock = clock
        self.atomic = atomic or state.atomic
        self.snapshot = snapshot or state.snapshot

    def start(self, seconds: int = WINDOW) -> dict:
        if environment.identity().get("environment") != "local-test":
            raise ValueError("攻城排期仅在本地测试服开放。")
        now = int(self.clock())
        event_id = uuid4().hex
        countries = sorted(self.table("country_setting"))
        if len(countries) < 2:
            raise ValueError("缺少攻城对阵所需的国家原表。")
        # Fixed local pairings. Group any odd remainder with the last pair.
        groups = [dict(defender=[countries[i]], attacker=countries[i + 1:i + 2])
                  for i in range(0, len(countries) - 1, 2)]
        if len(countries) % 2:
            groups[-1]["attacker"].append(countries[-1])
        end = now + integer(seconds, 3600, 12 * 3600)
        campaign = dict(id=event_id, start=now, end=end, resultEnd=end + RESULT_WINDOW,
                        groups=groups, members={}, logs=[],
                        fields={g["defender"][0]: {spot: dict(attacker=0, defender=0) for spot in view.SPOTS}
                                for g in groups})
        key = key_for(event_id)
        with self.atomic(shared_keys=(ACTIVE, key)) as unit:
            active = unit.records[ACTIVE] or {}
            if now < active.get("end", 0):
                raise ValueError("已有开放的攻城场次。")
            unit.records[key] = campaign
            unit.records[ACTIVE] = dict(current=event_id, previous=active.get("current"), end=end,
                                        _revision=active.get("_revision", 0))
        return campaign

    def register(self, registry):
        writers = {"siege/enter": self.enter, "siege/openingBet": self.bet, EXECUTE: self.fight,
                   "siege/discharge": self.discharge, "siege/lookSiegeResult": self.finish,
                   "trophy/completeTrophy": self.claim}
        readers = {"siege/getBrief": self.brief, GET_STATUS: self.status,
                   "siege/getPairings": self.pairings, "siege/getSiegeResultLog": self.results,
                   "ranking/getRankersInSiege": self.ranks, "trophy/getTrophyProgress": self.progress}
        selectors = {
            EXECUTE: lambda p: isinstance(p.get("battleInformation"), dict)
                and p["battleInformation"].get("battleType") == "SIEGE_BATTLE",
            "trophy/completeTrophy": lambda p: p.get("access") == ACCESS,
            "trophy/getTrophyProgress": lambda p: p.get("access") == ACCESS,
        }
        for api, action in {**writers, **readers}.items():
            previous = registry._handlers.get(api, make_handler(api))
            handler = self.service._guard(api, partial(self.call, api, action, api in writers))
            registry.register(api, self.delegate(previous, handler, selectors.get(api, lambda p: True)))
        for api, field in (("common/getEventStatuses", "siege"), ("deck/getDecks", "isEntrySiege")):
            previous = registry._handlers[api]
            registry.register(api, partial(self.decorate, field, previous))

    @staticmethod
    def delegate(previous, handler, selector):
        def select(params, session):
            return handler(params, session) if selector(params) else previous(params, session)
        return select

    def active(self) -> dict:
        with self.snapshot(shared_keys=(ACTIVE,)) as unit:
            return unit.records[ACTIVE] or {}

    def decorate(self, field, previous, params, session):
        base = previous(params, session)
        actor = self.service._player_id(session)
        if not actor or base.get("succeeded") is False:
            return base
        active = self.active()
        if not active.get("current"):
            return base
        key = key_for(active["current"])
        with self.snapshot(player_ids=(actor,), shared_keys=(key,)) as unit:
            player, campaign = unit.players.get(actor), unit.records[key]
            now = self.clock()
            if not campaign or not player or not self.eligible(player) or now >= campaign["resultEnd"]:
                return base
            try:
                self.group(campaign, player)
            except ValueError:
                return base
            entered = actor in campaign["members"]
            if field == "isEntrySiege":
                return {**base, field: entered and now < campaign["end"]}
            if now >= campaign["end"] and not entered:
                return base
            group, _ = self.group(campaign, player)
            fields = view.field_scores(campaign, group)
            lead = view.advantage(*(sum(row[side] for row in fields.values()) for side in view.SIDES))
            return {**base, field: dict(isEntry=entered, advantage=lead,
                    status="open" if now < campaign["end"] else "close", closeTime=campaign["end"],
                    endTime=campaign["end"], resultCloseTime=campaign["resultEnd"])}

    def call(self, api, action, write, params, session):
        actor = self.service._player_id(session)
        if not actor:
            return self.service._failure(api, "authentication required")
        try:
            active = self.active()
            past = api == "ranking/getRankersInSiege" and params.get("term") == "last"
            event_id = active.get("previous" if past else "current")
            if not event_id:
                if api == "ranking/getRankersInSiege":
                    return response_shapes.success(api, self.rank_page([], actor, params))
                raise ValueError("当前没有攻城场次。")
            key = key_for(event_id)
            manager = self.atomic if write else self.snapshot
            with manager(player_ids=(actor,), shared_keys=(ACTIVE, key)) as unit:
                pointer = unit.records[ACTIVE] or {}
                campaign = unit.records[key]
                if pointer.get("previous" if past else "current") != event_id or not campaign:
                    raise ValueError("攻城场次已切换，请刷新。")
                player = unit.players.get(actor)
                if not player or not self.eligible(player):
                    raise ValueError("请先解锁攻城战。")
                payload = action(campaign, player, params, self.clock())
            return response_shapes.success(api, payload)
        except (ValueError, state.StateConflictError, state.RetryableTransactionError) as error:
            return self.service._failure(api, str(error))

    @staticmethod
    def eligible(player: dict) -> bool:
        return bool(player.get("entity", {}).get("created") and int(player.get("unlockBits", 0)) & UNLOCK)

    @staticmethod
    def group(campaign: dict, player: dict) -> tuple[dict, str]:
        return view.pairing(campaign, player["entity"]["country"])

    @staticmethod
    def member(campaign: dict, player: dict) -> dict:
        member = campaign["members"].get(player["entity"]["playerId"])
        if not member or member["country"] != player["entity"]["country"]:
            raise ValueError("请先报名本期攻城战。")
        return member

    @staticmethod
    def require_open(campaign: dict, now: float) -> None:
        if now >= campaign["end"]:
            raise ValueError("本期攻城战已经结束。")

    @staticmethod
    def check_resources(player: dict, amounts: dict) -> None:
        for k, amount in amounts.items():
            if player["resources"][k]["amount"] < amount:
                raise ValueError("攻城资源不足：" + k)

    @staticmethod
    def deduct(player: dict, amounts: dict) -> None:
        for k, amount in amounts.items():
            player["resources"][k]["amount"] -= amount

    def enter(self, campaign, player, params, now):
        self.require_open(campaign, now)
        group, role = self.group(campaign, player)
        entity = player["entity"]
        actor = entity["playerId"]
        if actor in campaign["members"]:
            self.member(campaign, player)
            return {}
        for index in range(2):
            deck = player.get("decks", {}).get("siege", {}).get(str(index), {})
            raw = deck.get("ids", {}).get("0", "empty")
            if raw == "empty":
                raise ValueError("攻方及守方攻城编队均需配置主将。")
            self.formation(player, "siege", index)
        index = deck_index(role)
        deck = player["decks"]["siege"][str(index)]
        # The local opponent uses original card identities and a detached, reduced
        # formation. No fake account or inventory writes are required.
        ids = {key: character_id(value) for key, value in deck["ids"].items() if value != "empty"}
        cards = {cid: dict(deepcopy(player["characters"][cid]), skills={}) for cid in ids.values()}
        for card in cards.values():
            for stat in ("atk", "def", "int"):
                card[stat] = max(1, card[stat] // 3)
        foe = dict(entity=dict(playerId="siege-training-garrison", username="攻城守备队",
                               country=group["defender"][0] if role == "attacker" else group["attacker"][0],
                               level=entity["level"], created=True), characters=cards,
                   decks={"siege": {"0": dict(ids=ids, equip={}, tactics={})}})
        campaign["members"][actor] = dict(playerId=actor, username=entity["username"],
            country=entity["country"], level=entity["level"], role=role, rival=foe,
            score=0, won=0, lost=0, attempts=0, daily=dict.fromkeys(view.SPOTS, 0),
            charge=None, ticket=token_hex(16), bets={}, discharges={}, battles={},
            trophyLevel=0, trophyReceipts={}, seasonReward={})
        return {}

    def brief(self, campaign, player, params, now):
        group, role = self.group(campaign, player)
        member = campaign["members"].get(player["entity"]["playerId"])
        return view.summary(campaign, group, role, bool(member), now)

    @staticmethod
    def pairings(campaign, player, params, now):
        return {"pairings": {str(i): view.wire_pair(group) for i, group in enumerate(campaign["groups"])}}

    def status(self, campaign, player, params, now):
        member = self.member(campaign, player)
        group, _ = self.group(campaign, player)
        index = deck_index(member["role"])
        active_charge = member["charge"]
        rival = view.preview(member["rival"], 0)["0"]
        rival["playerId"] = member["ticket"]
        if member["attempts"] >= BATTLE_LIMIT or now >= campaign["end"]:
            rival = {"username": "empty", "playerId": member["ticket"]}
        return dict(selfDeck=view.self_deck(player, index), costs={"0": view.cost(self.table("battleCost"), player, index)},
                    rival=rival, situation=view.situation(campaign, group, now), charge=view.charge(member),
                    record=dict(won=member["won"], lost=member["lost"], dailyScores=deepcopy(member["daily"]),
                                globalTotalScore=member["score"]),
                    dischargeLogs={str(i): deepcopy(row) for i, row in enumerate(
                        row for row in reversed(campaign["logs"]) if row["field"] == group["defender"][0])},
                    siegeBattlePoint=self.trophy_progress(member),
                    siegeTicket=member["ticket"], consecutiveWinCount=(active_charge or {}).get("wins", 0))

    def bet(self, campaign, player, params, now):
        member = self.member(campaign, player)
        ticket = self.ticket(params)
        spot = str(integer(params.get("spot"), 1, len(view.SPOTS)))
        payment = {k: integer(params.get(k)) for k in BET_ITEMS}
        previous = member["bets"].get(ticket)
        if previous:
            if previous["spot"] != spot or previous["payment"] != payment:
                raise ValueError("投入凭据已用于其他选城或金额。")
            return deepcopy(previous["response"])
        self.require_open(campaign, now)
        if ticket != member["ticket"] or member["charge"] or member["attempts"] >= BATTLE_LIMIT:
            raise ValueError("当前无法投入，请刷新攻城战况。")
        rates = self.table("siege_bet_rate")
        power = 0
        for resource, amount in payment.items():
            row = rates[BET_ITEMS[resource]]
            rate, limit = integer(row["rate"], 1), integer(row["limit"])
            if amount % rate or amount > rate * limit:
                raise ValueError("攻城投入超过上限或不符合步长。")
            power += amount // rate
        if power <= 0:
            raise ValueError("至少投入一份攻城资源。")
        self.check_resources(player, payment)
        self.deduct(player, payment)
        member["charge"] = dict(spot=spot, power=power, wins=0)
        result = dict(charge=view.charge(member), siegeTicket=member["ticket"])
        member["bets"][ticket] = dict(spot=spot, payment=payment, response=deepcopy(result))
        return result

    @staticmethod
    def ticket(params: dict) -> str:
        ticket = params.get("siegeTicket")
        if not isinstance(ticket, str) or len(ticket) != 32:
            raise ValueError("缺少攻城操作凭据，请刷新战况。")
        return ticket

    def fight(self, campaign, player, params, now):
        member = self.member(campaign, player)
        ticket = self.ticket({"siegeTicket": params["battleInformation"].get("rivalId")})
        previous = member["battles"].get(ticket)
        if previous:
            return deepcopy(previous)
        self.require_open(campaign, now)
        charge = member["charge"]
        if ticket != member["ticket"] or not charge or member["attempts"] >= BATTLE_LIMIT:
            raise ValueError("请先选城投入兵力，或刷新已使用的出击凭据。")
        index = deck_index(member["role"])
        costs = view.cost(self.table("battleCost"), player, index)
        if not costs:
            raise ValueError("请先配置攻城主将。")
        self.check_resources(player, costs)
        rng = Random(randbits(128))
        feed = self.resolve_duel(player, member["rival"], index, rng, now, attack_kind="siege",
                                 defense_kind="siege", mode=SkillBattleMode.SIEGE)
        used = Counter(feed["information"]["battle"]["usedTactics"]["attacker"].values())
        for tactic, amount in used.items():
            stock = player["tactics"][tactic]
            if stock["amount"] < amount:
                raise ValueError("攻城战术数量不足。")
            stock["amount"] -= amount
        self.deduct(player, costs)
        won = feed["log"]["winner"] == "attacker"
        score = (charge["power"] + 1) if won else 0
        group, role = self.group(campaign, player)
        spot = charge["spot"]
        view.field_scores(campaign, group)[spot][role] += score
        member["score"] += score
        member["daily"][spot] += score
        member["attempts"] += 1
        member["won" if won else "lost"] += 1
        next_power = charge["power"] + 1 if won else 0
        streak = charge["wins"] + 1 if won else 0
        member["charge"] = dict(spot=spot, power=next_power, wins=streak) if won else None
        member["ticket"] = token_hex(16)
        feed["log"]["battleId"] = ticket
        feed["result"]["siege"] = dict(consecutiveWin=streak, prevPower=charge["power"],
                                       afterPower=next_power, bonus=score)
        feed["information"]["attacker"]["resources"] = {
            name: {k: player["resources"][name][k] for k in ("amount", "maxAmount")}
            for name in view.RESOURCES}
        feed["result"]["points"] = dict(attacker=score, defender=0)
        feed.update(winner=feed["log"]["winner"], defenderName=feed["log"]["defenderName"], payment={}, bonus={})
        member["battles"][ticket] = deepcopy(feed)
        return feed

    def discharge(self, campaign, player, params, now):
        member = self.member(campaign, player)
        ticket = self.ticket(params)
        if ticket in member["discharges"]:
            return deepcopy(member["discharges"][ticket])
        self.require_open(campaign, now)
        charge = member["charge"]
        if ticket != member["ticket"] or not charge or not charge["wins"]:
            raise ValueError("请先完成一次获胜的攻城出击。")
        amount = self.release(campaign, player, member, now)
        response = dict(self.status(campaign, player, params, now), gainBlackSoul=amount)
        member["discharges"][ticket] = deepcopy(response)
        return response

    def release(self, campaign, player, member, now):
        charge = member["charge"]
        amount = charge["power"]
        to_inbox = grant_or_parcel(self.service, player, {BLACK_SOUL: amount},
            issuance_id="siege:" + campaign["id"] + ":" + member["ticket"],
            authority="siege", reference=campaign["id"], created_time=now)
        group, _ = self.group(campaign, player)
        campaign["logs"].append(dict(field=group["defender"][0], role=member["role"],
                                     stage=0, spot=int(charge["spot"]), score=amount, username=member["username"]))
        campaign["logs"] = campaign["logs"][-120:]
        member["charge"] = None
        member["ticket"] = token_hex(16)
        return 0 if to_inbox else amount

    def results(self, campaign, player, params, now):
        member = self.member(campaign, player)
        return view.result_log(campaign, self.group(campaign, player)[0], member, now)

    def finish(self, campaign, player, params, now):
        member = self.member(campaign, player)
        if now < campaign["end"] or now >= campaign["resultEnd"]:
            raise ValueError("当前不在攻城结算领奖时段。")
        if member["charge"] and member["charge"]["wins"]:
            self.release(campaign, player, member, now)
        if not member["seasonReward"] and member["score"]:
            group, role = self.group(campaign, player)
            winner = view.stage_winners(campaign, group, now)["day0"]
            amount = (2 if winner == role else 1) * member["score"]
            queued = grant_or_parcel(self.service, player, {BLACK_SOUL: amount},
                issuance_id="siege-result:" + campaign["id"] + ":" + member["ticket"],
                authority="siege", reference=campaign["id"], created_time=now)
            member["seasonReward"] = dict(amount=amount, toInbox=queued)
        return self.results(campaign, player, params, now)

    @staticmethod
    def rank_page(rows, actor, params):
        start, end = integer(params.get("startIndex", 0)), integer(params.get("endIndex", 0))
        if start > end or end - start > 100:
            raise ValueError("无效的攻城排行区间。")
        mine = next((row for row in rows if row["playerId"] == actor), {"rank": -1})
        return dict(entries=len(rows), myRecord=mine,
                    rankers={str(i): row for i, row in enumerate(rows[start:end + 1])})

    def ranks(self, campaign, player, params, now):
        role = params.get("role")
        if role not in (*view.SIDES, "all") or params.get("term") not in ("current", "last"):
            raise ValueError("无效的攻城排行类型。")
        return self.rank_page(view.ranking(campaign, role), player["entity"]["playerId"], params)

    def trophy_rules(self):
        return sorted(self.table("siegeBattle_trophy").values(), key=lambda row: row["clearAmount"])

    def trophy_progress(self, member):
        level = member["trophyLevel"]
        rules = self.trophy_rules()
        status = ("lock" if level == len(rules) else
                  "complete" if member["won"] >= rules[level]["clearAmount"] else "accept")
        return dict(level=min(level + 1, len(rules)), status=status)

    def progress(self, campaign, player, params, now):
        return {CATEGORY: self.trophy_progress(self.member(campaign, player))}

    def claim(self, campaign, player, params, now):
        member = self.member(campaign, player)
        operation = duel_operation(params)
        if params.get("category") != CATEGORY:
            raise ValueError("无效的攻城目标奖励。")
        previous = member["trophyReceipts"].get(operation)
        if previous:
            return deepcopy(previous)
        progress = self.trophy_progress(member)
        if progress["status"] != "complete":
            return dict(progress={CATEGORY: progress}, rewards={}, toInbox={})
        rule = self.trophy_rules()[member["trophyLevel"]]
        result = grant_trophy(self.service, player, rule, scope="siege", period=campaign["id"], now=now)
        member["trophyLevel"] += 1
        result["progress"] = {CATEGORY: self.trophy_progress(member)}
        member["trophyReceipts"][operation] = deepcopy(result)
        return result



def register(registry, gameplay):
    if environment.identity().get("environment") == "local-test":
        LocalSiege(gameplay).register(registry)
