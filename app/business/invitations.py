"""Account-scoped invitation codes and atomic new-character attribution."""
from __future__ import annotations

import json
import re
import secrets
import threading
import time
from collections import Counter
from collections.abc import Callable
from functools import lru_cache, update_wrapper
from pathlib import Path

from app import db, paths, state
from app.business import response_shapes
from app.business.social_inbox_services import SocialInboxServices

MY_CODE = "invitation/getMyCode"
GET_PLAYER = "invitation/getPlayer"
CREATE = "auth/createPlayer"
OWNER = "invitation-owner-v1"
CODE = "invitation-code-v1"
RECEIPT = "invitation-receipt-v1"
QUOTA = "invitation-quota-v1"
# LoginTextArea accepts ten characters in the original login UI.
ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
CODE_PATTERN = re.compile(f"[{ALPHABET}]{{10}}")


@lru_cache(maxsize=1)
def settings() -> dict:
    config = json.loads((Path(paths.CONFIG_DIR) / "invitations.json").read_text(encoding="utf-8"))
    if config["source"] != "compat" or type(config["inviterRewardLimit"]) is not int or config["inviterRewardLimit"] < 0:
        raise ValueError("invalid invitation compatibility configuration")
    return config


class LookupBudget:
    """Bound guesses per account and total work per process, without database writes."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.lock = threading.Lock()
        self.until = 0.0
        self.total = 0
        self.accounts: Counter[str] = Counter()

    def allow(self, actor: str) -> bool:
        with self.lock:
            now = self.clock()
            if now >= self.until:
                self.until = now + 60
                self.total = 0
                self.accounts.clear()
            if self.total >= 1024 or self.accounts[actor] >= 12:
                return False
            self.total += 1
            self.accounts[actor] += 1
            return True


LOOKUPS = LookupBudget()


class CodeCollision(Exception):
    pass


class InvalidInvitation(Exception):
    pass


def new_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(10))


def normalize(value: object) -> str:
    if isinstance(value, str) and value.isascii() and len(value) <= 32:
        code = value.strip().upper()
        if CODE_PATTERN.fullmatch(code):
            return code
    return ""


class Invitations:
    def __init__(self, service) -> None:
        self.service = service
        self.inbox = SocialInboxServices(service)

    def register(self, registry) -> None:
        registry.register(MY_CODE, update_wrapper(self.service._guard(MY_CODE, self.my_code), self.my_code))
        registry.register(GET_PLAYER, self.lookup)

    def my_code(self, params: dict, session: dict | None) -> dict:
        actor = self.service._player_id(session)
        if not actor:
            return self.service._failure(MY_CODE, "authentication required")
        if not self.service.load_state(actor)["entity"].get("created"):
            return response_shapes.success(MY_CODE, {"invitation": {"myCode": ""}})
        owner_key = (OWNER, actor)
        for _ in range(5):
            with state.snapshot(shared_keys=(owner_key,)) as unit:
                if record := unit.records[owner_key]:
                    return response_shapes.success(MY_CODE, {"invitation": {"myCode": record["code"]}})
            try:
                code = self.allocate(actor, owner_key)
                return response_shapes.success(MY_CODE, {"invitation": {"myCode": code}})
            except CodeCollision:
                continue
        return self.service._failure(MY_CODE, "invitation code allocation unavailable")

    @staticmethod
    def allocate(actor: str, owner_key: state.transactions.SharedKey) -> str:
        code = new_code()
        code_key = (CODE, code)
        with state.atomic(player_ids=(actor,), shared_keys=(owner_key, code_key)) as unit:
            if not unit.players[actor]["entity"].get("created"):
                raise CodeCollision  # Owner was replaced while assigning a code.
            if unit.records[owner_key] is not None or unit.records[code_key] is not None:
                raise CodeCollision
            unit.records[owner_key] = {"code": code}
            unit.records[code_key] = {"playerId": actor}
        return code

    @staticmethod
    def find_owner(actor: str, value: object) -> tuple[str, str]:
        if not LOOKUPS.allow(actor) or not (code := normalize(value)):
            raise InvalidInvitation
        key = (CODE, code)
        with state.snapshot(shared_keys=(key,)) as unit:
            record = unit.records[key]
            owner = record.get("playerId") if record else None
        if not owner or owner == actor:
            raise InvalidInvitation
        return code, owner

    def lookup(self, params: dict, session: dict | None) -> dict:
        actor = self.service._player_id(session)
        if not actor:
            return self.service._failure(GET_PLAYER, "authentication required")
        invitation = {}
        try:
            _, owner = self.find_owner(actor, params.get("code"))
            if self.service.load_state(owner)["entity"].get("created"):
                invitation["playerId"] = owner
        except InvalidInvitation:
            pass  # The client selects its own native invalid-code dialog.
        return response_shapes.success(GET_PLAYER, {"invitation": invitation})

    def create(self, value: object, actor: str, new_player: Callable[[], dict]) -> dict:
        try:
            code, owner = self.find_owner(actor, value)
            code_key, receipt_key, quota_key = (CODE, code), (RECEIPT, actor), (QUOTA, owner)
            keys = (code_key, receipt_key, quota_key)
            with state.atomic(player_ids=(actor, owner), create_players=(actor,), shared_keys=keys) as unit:
                previous = unit.records[receipt_key]
                current = unit.players[actor]
                if ((unit.records[code_key] or {}).get("playerId") != owner
                        or not unit.players[owner]["entity"].get("created")):
                    raise InvalidInvitation
                if current["entity"].get("created"):
                    if not previous or previous["code"] != code or previous["inviter"] != owner:
                        raise InvalidInvitation
                elif previous:
                    raise InvalidInvitation
                else:
                    candidate = new_player()
                    candidate["_revision"] = current["_revision"]
                    self.stage_rewards(unit, actor, owner, code, candidate)
                    unit.players[actor] = candidate
        except InvalidInvitation:
            return self.service._failure(CREATE, "invalid or ineligible invitation code")
        except Exception as exc:
            if db.duplicate_player_name(exc):
                return self.service._failure(CREATE, "player name is already in use")
            raise
        return self.service._success(CREATE, {"playerId": actor})

    def stage_rewards(self, unit: state.UnitOfWork, actor: str, owner: str, code: str, player: dict) -> None:
        config = settings()
        now = int(time.time())
        source = {"kind": "gameplay", "authority": "compat:invitation", "reference": actor}
        invitee_parcel = self.inbox.stage_parcel(player, issuance_id=f"invitation:{actor}:invitee",
                                              source=source, rewards=config["inviteeRewards"], created_time=now)
        key = (QUOTA, owner)
        quota = unit.records[key] or {"count": 0}
        inviter_parcel = None
        if quota["count"] < config["inviterRewardLimit"]:
            inviter_parcel = self.inbox.stage_parcel(unit.players[owner], issuance_id=f"invitation:{actor}:inviter",
                                                   source=source, rewards=config["inviterRewards"], created_time=now)
            quota["count"] += 1
            unit.records[key] = quota
        unit.records[(RECEIPT, actor)] = {"inviter": owner, "code": code, "createdTime": now,
                                         "inviteeParcel": invitee_parcel, "inviterParcel": inviter_parcel}
