"""First playable slice: login, player bootstrap, main map, and missions 1-4."""
from __future__ import annotations

import copy
import os
import datetime as dt
import json
import re
import secrets
import threading
import time
from functools import cached_property
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.business.tutorial_production import TutorialFieldProduction
from app.business.restaurant_production import RestaurantProduction
from app.business.fixed_resource_production import FixedResourceProduction
from app.business.production_batch import ProductionBatch
from app.business.automatic_production import AutomaticProduction
from app.business.production_task_actions import ProductionTaskActions
from app.business.building_evolution import BuildingEvolution
from app.business.action_points import recover_action_points, sync_action_point_timers
from app.business.shop_availability import (
    remember_compatibility_shop_unlocks, remember_shop_unlocks, restore_building_shop_unlocks,
)
from app import db, environment, paths, sessions, state
from app.business import character_collection, decks, mission_validation, placeholders, response_shapes
from app.business.mission_chain import (
    DEFAULT_BUTTON_BITS, FRIEND_TUTORIAL, SCREENSHOT_BIT, WIRE_BUTTON_MASK, MissionChain, SYSTEM_MISSION, UNLOCK_BITS,
)
from app.business.registry import Registry
from app.business.player_services import PlayerServices, expansion_terms, integer, normalize_storage_expansions
from app.business.storage_expansion import NATIVE_EXPANSION_APIS, StorageExpansion
from app.business.read_snapshots import READ_APIS, ReadDict, ReadSnapshots
from app.business.progression import ProgressionServices, level_cap
from app.business.city_services import CityServices
from app.business.city_kokudaka import KokudakaError, main_city_kokudaka
from app.business.city_production_services import CityProductionServices
from app.business.card_growth_services import CardGrowthServices, SELL_TACTICS, TRANSFER_CHARACTERS
from app.business.character_powerup import CharacterPowerUp
from app.business.character_evolution import CharacterEvolution
from app.business.card_issuance import CARD_ISSUANCE, GENERIC_ISSUANCE, CardChannel, CardIssuance
from app.business.character_skill_policy import skill_policy
from app.business.character_inheritance import CharacterInheritance
from app.business.character_items import CharacterItems
from app.business.equip_powerup import EquipPowerUp
from app.business.equip_evolution import EquipEvolution
from app.business.skill_refresh import SkillRefresh
from app.business.ordinary_lottery import OrdinaryLottery
from app.business.travel_trade import TravelTrade, TradeLockError, validate_travel_locks
from app.business.daily_missions import DailyMissions
from app.business.account_daily_policy import login_stamps
from app.business.local_compat.local_card_skills import ENABLE_FILE, LocalCardSkills
from app.business.account_progress_services import AccountProgressServices
from app.tables import TableCatalog, TableError, default_catalog

StateLoader = Callable[[str], dict[str, Any]]
StateSaver = Callable[[dict[str, Any], str], None]

DEFAULT_COUNTRY = "country01"
DEFAULT_NAVIGATOR = "navi8000101"
DEFAULT_COLOR = "color1"
TUTORIAL_CARD_MISSION = "po_mission_00024"
TUTORIAL_FINALE = "po_mission_00013"
# Original fixed reward slots and number of cards for each verified mission.
TUTORIAL_CARD_REWARDS = {TUTORIAL_CARD_MISSION: (5, 5), TUTORIAL_FINALE: (7, 1)}

ITEM_TO_RESOURCE = {
    "item11_0000101": "gold",
    "item11_0000201": "wood",
    "item11_0000301": "food",
    "item11_0000401": "iron",
    "item11_0000801": "credit",
    "item11_0000802": "credit",
}


def _now() -> float:
    return float(int(time.time()))


def _deep(value: Any) -> Any:
    return copy.deepcopy(value)


def _merge_defaults(default: dict[str, Any], current: Any) -> dict[str, Any]:
    if not isinstance(current, dict):
        return _deep(default)
    result = _deep(default)
    for key, value in current.items():
        if isinstance(result.get(key), dict) and isinstance(value, dict):
            result[key] = _merge_defaults(result[key], value)
        else:
            result[key] = _deep(value)
    return result


def _coord(value: Any) -> tuple[int, int] | None:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    if isinstance(value, dict):
        value = [value.get("0", value.get("x")), value.get("1", value.get("y"))]
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    try:
        return integer(value[0]), integer(value[1])
    except (TypeError, ValueError):
        return None


def _coord_key(x: int, y: int) -> str:
    return f"{x},{y}"


def _parse_ids(value: Any) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    if value is None:
        return []
    text = str(value).strip()
    if not text:
        return []
    if text.startswith("["):
        try:
            decoded = json.loads(text)
            if isinstance(decoded, list):
                return [str(item).strip() for item in decoded if str(item).strip()]
        except ValueError:
            pass
    return [item for item in re.split(r'[,\s\[\]"]+', text) if item]


class GameplayService:
    """Table-driven handlers with injectable persistence for tests."""

    def __init__(
        self,
        *,
        catalog: TableCatalog | None = None,
        read_version: Callable[[str], Any] | None = None,
        load_state: StateLoader | None = None,
        save_state: StateSaver | None = None,
        session_store: Any | None = None,
    ) -> None:
        self.catalog = catalog or default_catalog()
        self.load_state = load_state or state.load
        self.save_state = save_state or state.save
        self.session_store = session_store or sessions
        self.missions = MissionChain(self.catalog)
        self._locks: dict[str, threading.RLock] = {}
        self._locks_guard = threading.Lock()
        self._reads = ReadSnapshots(read_version or (state.read_version if load_state is None else None))

    def register(self, registry: Registry) -> Registry:
        handlers = {
            "auth/createPlayer": self.create_player,
            "auth/gameLogin": self.game_login,
            "auth/guestLogin": self.guest_login,
            "auth/login": self.auth_login,
            "auth/refreshToken": self.refresh_token,
            "auth/registerName": self.register_name,
            "common/getPlayerParams": self.get_player_params,
            "common/getCharacters": self.get_characters,
            "common/getSelectCharacters": self.get_select_characters,
            "common/getEventStatuses": self.get_event_statuses,
            "common/getShopsale": self.get_shop_sale,
            "debug/debugLogin": self.debug_login,
            "debug/devLogin": self.dev_login,
            "deck/getAvatarCharacters": self.get_avatar_characters,
            "deck/getDecks": self.get_decks,
            "deck/setDecks": self.set_decks,
            "friend/findFriendsAndSend": self.open_friend_tutorial,
            "politic/map/getMapData": self.get_map_data,
            "politic/building/getBuildCounts": self.get_build_counts,
            "politic/building/getDrafts": self.get_drafts,
            character_collection.API: self.get_character_collection,
            "politic/mission/changeState": self.change_mission_state,
            "politic/mission/getMissionsInProgress": self.get_missions_in_progress,
            "politic/mission/getStatesFromAllMissions": self.get_mission_states,
            "politic/mission/setWorkingValue": self.set_working_value,
            "politic/task/completeTasks": self.complete_tasks,
            "politic/task/progressBuildTask": self.progress_build_task,
            "politic/task/submitBuildAndComplete": self.submit_build_and_complete,
            "politic/task/submitBuildTask": self.submit_build_task,
            "politic/task/submitProduceTask": self.submit_produce_task,
            "politic/task/submitBulkProduceTasks": self.submit_bulk_produce_tasks,
        }
        for api, handler in handlers.items():
            registry.register(api, self._guard(api, handler))
        PlayerServices(self).register(registry)
        ProgressionServices(self).register(registry)
        CityServices(self).register(registry)
        ProductionTaskActions(self).register(registry)
        evolution = BuildingEvolution(self)
        registry.register("politic/building/conflateBuilding", self._guard(
            "politic/building/conflateBuilding",
            lambda params, session: evolution.call("politic/building/conflateBuilding", evolution.evolve, params, session)))
        # A-H integration review: only endpoints backed by current save state
        # and complete local transactions. Provider-dependent candidates stay
        # unmounted; see docs/analysis/parallel-342/review/README.md.
        CityProductionServices(self).register(registry, apis=frozenset({
            "politic/shop/sellBuildings",
        }))
        CardGrowthServices(self).register(registry, apis=frozenset({
            "deck/sellCharacters", "deck/sellEquips", SELL_TACTICS, TRANSFER_CHARACTERS,
            "politic/lottery/getSouls",
        }))
        StorageExpansion(self).register(registry)
        CharacterPowerUp(self).register(registry)
        CharacterEvolution(self).register(registry)
        EquipEvolution(self).register(registry)
        SkillRefresh(self).register(registry)
        CharacterInheritance(self).register(registry)
        CharacterItems(self).register(registry)
        EquipPowerUp(self).register(registry)
        OrdinaryLottery(self).register(registry)
        TravelTrade(self).register(registry)
        DailyMissions(self).register(registry)
        # Resolve the monthly plan at request time, including on a long-lived server.
        for api in ("common/getLoginStampSheet", "common/stampLoginSheet"):
            registry.register(api, self._guard(api, lambda params, session, api=api:
                login_stamps(self).call(api, params, session)))
        AccountProgressServices(self).register(registry, apis=frozenset({
            "common/getPlayerCogid", "plugin/getPluginData",
            "plugin/getPluginLog", "plugin/addPluginLog",
            "trophy/getTrophyProgress", "trophy/completeTrophy", "trophy/messageWindowTrophy",
        }))
        return registry

    def _lock_for(self, player_id: str) -> threading.RLock:
        with self._locks_guard:
            return self._locks.setdefault(player_id, threading.RLock())

    def _guard(self, api: str, handler: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
        def guarded(
            params: dict[str, Any], session: dict[str, Any] | None
        ) -> dict[str, Any]:
            player_id = self._player_id(session)
            if not player_id:
                return handler(params, session)
            with self._lock_for(player_id):
                if api not in READ_APIS:
                    self._reads.invalidate(player_id)
                try:
                    return handler(params, session)
                except state.StateConflictError:
                    payload = None
                    if api == "politic/mission/changeState":
                        current, _ = self._load(player_id)
                        ids = _parse_ids(params.get("missionIds")) or _parse_ids(params.get("missionId"))
                        payload = self._mission_refusal_payload(current, ids)
                    return self._failure(api, "state changed concurrently; retry", payload=payload)
                except KokudakaError as exc:
                    return self._failure(api, str(exc), fatal=True)
                except TradeLockError as exc:
                    return self._failure(api, str(exc))

        return guarded

    def _failure(
        self,
        api: str,
        message: str,
        *,
        payload: dict[str, Any] | None = None,
        fatal: bool | None = None,
    ) -> dict[str, Any]:
        # PC GameRestarter.cs:70-114 checks presence, not the value, of
        # errorReason. Bare-map consumers enumerate the root or treat unknown
        # keys as a successful save; they cannot safely consume envelope errors.
        if response_shapes.shape_for(api) is response_shapes.ResponseShape.BARE_MAP:
            return {"errorReason": message}
        # LoginEnvironment.createNewPlayer ignores its result and unconditionally
        # calls callback(true). Keep the native filter until that callback changes.
        if api == "auth/createPlayer":
            fatal = True
        elif fatal is None:
            # Native callbacks apply balance deltas or retain local warehouse
            # moves on success. The error filter forces a reload on rejection.
            fatal = (api in {SELL_TACTICS, TRANSFER_CHARACTERS} | NATIVE_EXPANSION_APIS
                     or message in {"invalid token", "authentication required", "debug login key mismatch", "debug login disabled"}
                     or message.startswith(("stub has no assets:", "session store "))
                     or any(marker in message for marker in (
                         "migration required", "needs explicit migration", "requires repair", "invalid saved",
                         "duplicate inventory", "saved mission", "missing trusted",
                         "production settlement state mismatch",
                         "mission reward table row is missing")))
        body = placeholders.payload(api)
        body.pop("errorReason", None)
        body.update(payload or {})
        if fatal:
            body.update(succeeded=False, errorReason=message, message=message)
        else:
            conflict = "concurrent" in message
            body.pop("errorReason", None)
            body.update(succeeded=False, recoverable=True,
                        errorCode="state_conflict" if conflict else "business_rejected",
                        message=("状态已更新，请刷新后重试：" if conflict else "操作未完成：") + message)
        return response_shapes.success(api, body)

    def _success(
        self, api: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        body = placeholders.payload(api)
        # GameRestarter.isError treats even an empty errorReason as failure.
        # Contract read keys include the error branch; omit its default here.
        body.pop("errorReason", None)
        body.update(payload or {})
        return response_shapes.success(api, body)

    @staticmethod
    def _player_id(session: dict[str, Any] | None) -> str:
        return str((session or {}).get("playerId") or "")

    def _load(self, player_id: str) -> tuple[dict[str, Any], bool]:
        raw = self.load_state(player_id)
        merged = self._prepare_state(raw, player_id)
        return merged, merged != raw

    def _read_state(self, player_id: str, *, prepare: bool = True) -> tuple[dict, bool]:
        from app.business.action_points import ACTION_POINT_KEYS, RECOVER_INTERVAL

        def valid(player: dict) -> bool:
            if not prepare or not player.get("entity", {}).get("created"):
                return True
            now = int(_now())
            for key in ACTION_POINT_KEYS:
                box = player["actionPoints"][key]
                if box["point"] < box["maxPoint"]:
                    stamp = box.get("confirmTime", 0)
                    if not stamp or now >= stamp + RECOVER_INTERVAL:
                        return False
                elif box.get("confirmTime"):
                    return False
            return True

        with self._lock_for(player_id):
            return self._reads.read(player_id, "prepared" if prepare else "raw",
                lambda: self._load(player_id) if prepare else (self.load_state(player_id), False),
                valid=valid, signature=getattr(self.catalog, "read_signature", None) if prepare else None)

    @cached_property
    def _local_card_skills(self) -> LocalCardSkills | None:
        if (environment.identity().get("environment") == "local-test"
                and (Path(paths.DATA_DIR) / ENABLE_FILE).is_file()):
            return LocalCardSkills(self._table("skill"))
        return None

    def initial_card_skills(self, *source: str) -> dict:
        """Legacy marker API; normal new cards use CharacterSkillPolicy."""
        policy = self._local_card_skills
        return policy.roll(source) if policy is not None else {}

    @cached_property
    def tutorial_production(self) -> TutorialFieldProduction:
        return TutorialFieldProduction(self)

    @cached_property
    def restaurant_production(self) -> RestaurantProduction:
        return RestaurantProduction(self)

    @cached_property
    def fixed_production(self) -> FixedResourceProduction:
        return FixedResourceProduction(self)

    @cached_property
    def production_batch(self) -> ProductionBatch:
        return ProductionBatch(self)

    @cached_property
    def automatic_production(self) -> AutomaticProduction:
        return AutomaticProduction(self)

    def _production_for(self, player: dict, building_id: Any, product_id: Any = None):
        key, record, row = self.tutorial_production.owned(player, building_id)
        if row.get("produceType") in ("auto", "friend"):
            return self.automatic_production
        if record.get("buildingTypeId") == RestaurantProduction.FIELD:
            return self.restaurant_production
        if (record.get("buildingTypeId") == TutorialFieldProduction.FIELD
                and (product_id == TutorialFieldProduction.PRODUCT
                     or key in self.tutorial_production.plans(player))):
            return self.tutorial_production
        return self.fixed_production

    def submit_produce_task(self, params: dict[str, Any], session: dict[str, Any] | None) -> dict[str, Any]:
        api = "politic/task/submitProduceTask"

        def start(player: dict, request: dict) -> dict:
            return self._production_for(player, request.get("buildingId"), request.get("productId")).start(player, request)

        return self.tutorial_production.call(api, start, params, session)

    def submit_bulk_produce_tasks(self, params: dict[str, Any], session: dict[str, Any] | None) -> dict[str, Any]:
        api = "politic/task/submitBulkProduceTasks"
        return self.production_batch.call(api, self.production_batch.start, params, session)

    def _save(self, player: dict[str, Any], player_id: str) -> None:
        self._reads.invalidate(player_id)
        self._prepare_save(player)
        self.save_state(player, player_id)

    def _prepare_save(self, player: dict[str, Any]) -> None:
        validate_travel_locks(player)
        self._refresh_kokudaka(player)
        now = int(_now())
        normalize_storage_expansions(player, now)
        if player.get("entity", {}).get("created"):
            remember_compatibility_shop_unlocks(player, self.missions.rows())
            sync_action_point_timers(player, now)

    def _refresh_kokudaka(self, player: dict[str, Any]) -> int:
        player["kokudaka"] = main_city_kokudaka(player, self._table("building"))
        return player["kokudaka"]

    def _level_row(self, level: int = 1) -> dict[str, Any]:
        rows = self._table("playerLevel")
        return rows.get(str(level)) or {}

    def _max_level(self) -> int:
        levels = []
        for key in self._table("playerLevel"):
            try:
                levels.append(int(key))
            except (TypeError, ValueError):
                continue
        return max(levels, default=1)

    def _table(self, name: str) -> dict[str, Any]:
        try:
            return self.catalog.load(name)
        except TableError:
            return {}

    def _default_state(self, player_id: str) -> dict[str, Any]:
        level = self._level_row(1)
        return {
            "version": 2,
            "entity": {
                "playerId": player_id,
                "created": False,
                "username": "",
                "country": "",
                "level": 1,
                "exp": 0,
                "cap": self._max_level(),
                "currentMapKey": "map001",
                "maxMapCount": 1,
            },
            "actionPoints": {
                "politicPoint": {
                    "point": int(level.get("PP") or 0),
                    "maxPoint": int(level.get("PP") or 0),
                    "confirmTime": 0.0,
                },
                "missionPoint": {
                    "point": int(level.get("MP") or 0),
                    "maxPoint": int(level.get("MP") or 0),
                    "confirmTime": 0.0,
                },
                "battlePoint": {
                    "point": int(level.get("BP") or 0),
                    "maxPoint": int(level.get("BP") or 0),
                    "confirmTime": 0.0,
                },
            },
            # Neutral merge defaults. Starting resources are granted only when
            # creating a character, never while loading an existing save.
            "resources": {
                key: {"amount": 0, "maxAmount": int(level.get(field) or 0)}
                for key, field in (
                    ("gold", "maxGold"),
                    ("wood", "maxWood"),
                    ("food", "maxFood"),
                    ("iron", "maxIron"),
                    ("stone", 0),
                    ("credit", 0),
                )
            },
            "kokudaka": 0,
            "navigator": {"id": "", "colorIndex": DEFAULT_COLOR},
            "counters": {
                "buildingCount": 0,
                "characterCount": 0,
                "equipCount": 0,
                "errantryTimes": 0,
                "nextBuildingId": 1,
            },
            "buildings": {},
            "occupiedGrids": {},
            "produce": {},
            "items": {},
            # Mission 1 grants the country-specific castle through item04.
            "drafts": {},
            "missions": self.missions.baseline_states(),
            "missionProgress": {},
            "missionRewards": {},
            "unlockBits": self.missions.unlock_bits(self.missions.baseline_states()),
            "characters": {},
            "decks": {},
            "lessonsDone": [],
        }

    def _prepare_state(self, raw: dict[str, Any], player_id: str) -> dict[str, Any]:
        result = _merge_defaults(self._default_state(player_id), raw)
        if isinstance(raw.get("drafts"), dict):
            result["drafts"] = _deep(raw["drafts"])
        result["entity"]["playerId"] = player_id
        if not isinstance(result.get("missions"), dict):
            result["missions"] = {}
        result["missions"].setdefault("0", "C")
        result["unlockBits"] = self._unlock_bits(result)
        for key in ("buildings", "occupiedGrids", "produce", "items", "characters", "decks"):
            if not isinstance(result.get(key), dict):
                result[key] = {}
        self._restore_tutorial_card_rewards(result)
        if result["entity"].get("created"):
            definitions = self._table("building")
            if definitions:
                restore_building_shop_unlocks(result, definitions)
            remember_compatibility_shop_unlocks(result, self.missions.rows())
        result["counters"]["buildingCount"] = len(result["buildings"])
        result["counters"]["characterCount"] = len(result["characters"])
        self._apply_limits(result)
        if result["entity"].get("created"):
            recover_action_points(result, int(_now()))
            if self._local_card_skills is not None:
                self._local_card_skills.backfill(result)
        country = str(result["entity"].get("country") or DEFAULT_COUNTRY)
        result["decks"] = decks.initialize(
            result, self._level_row(int(result["entity"].get("level") or 1)),
            self._table("beginning_equipment").get(country) or {}, self._table("item01"),
        )
        self._refresh_kokudaka(result)
        return result

    def _apply_limits(self, player: dict[str, Any]) -> None:
        level = self._level_row(int(player["entity"].get("level") or 1))
        if not level:
            return
        for point_key, level_key in (
            ("politicPoint", "PP"),
            ("missionPoint", "MP"),
            ("battlePoint", "BP"),
        ):
            box = player["actionPoints"][point_key]
            cap = int(level.get(level_key) or box.get("maxPoint") or 0)
            box["maxPoint"] = cap
            # UserStatus.setActionPoint allows stored values above maxPoint;
            # reading a player must not destroy previously saved excess points.
            box["point"] = max(int(box.get("point") or 0), 0)
        for resource_key, level_key in (
            ("gold", "maxGold"),
            ("wood", "maxWood"),
            ("food", "maxFood"),
            ("iron", "maxIron"),
        ):
            player["resources"][resource_key]["maxAmount"] = int(
                level.get(level_key) or 0
            )
        # UserStatus.addResourceValue clamps to maxAmount after every debit.
        # The legacy zero placeholder erases positive credit on the native HUD.
        # Negative caps are the client's explicit uncapped representation;
        # the backend still validates balances with its integer storage bound.
        if player["resources"]["credit"].get("maxAmount") == 0:
            player["resources"]["credit"]["maxAmount"] = -1
        limit = int((self._table("defines").get("level_limit") or {}).get("value") or self._max_level())
        player["entity"]["cap"] = level_cap(player, self._table("playerLevel"), self.missions.rows(), limit)
        map_count = sum(bool(level.get(f"mapSize{i}")) for i in range(5))
        player["entity"]["maxMapCount"] = max(1, map_count)

    def _map_size(self, player: dict[str, Any]) -> tuple[int, int]:
        level = self._level_row(int(player["entity"].get("level") or 1))
        size = level.get("mapSize0") or [30, 30]
        return int(size[0]), int(size[1])

    def _initial_characters(self, country: str) -> dict[str, dict[str, Any]]:
        equipment = self._table("beginning_equipment")
        row = equipment.get(country) or equipment.get(DEFAULT_COUNTRY) or {}
        item_ids: list[str] = []
        for key in ("questCharacters", "attackCharacters", "defenseCharacters"):
            item_ids.extend(str(item) for item in row.get(key) or [])
        items = self._table("item01")
        characters = self._table("character")
        result: dict[str, dict[str, Any]] = {}
        seen: set[str] = set()
        for item_id in item_ids:
            base_id = str((items.get(item_id) or {}).get("parameterId") or "")
            if not base_id or base_id in seen:
                continue
            seen.add(base_id)
            source = characters.get(base_id) or {}
            record = self._new_character(base_id, source, issuance=CardIssuance(CardChannel.STARTER, country))
            result[str(len(result) + 1)] = record
        return result

    def _new_character(self, base_id: str, source: dict, *, skills: dict | None = None,
                       issuance: CardIssuance = GENERIC_ISSUANCE) -> dict:
        provenance = {}
        if skills is None:
            skills = skill_policy(self).initial(dict(source, id=base_id), issuance=issuance)
            provenance[CARD_ISSUANCE] = issuance.record()
        return {
            "atk": float(source.get("atk") or 0),
            "def": float(source.get("def") or 0),
            "int": float(source.get("int") or 0),
            "atkAdd": 0.0,
            "defAdd": 0.0,
            "intAdd": 0.0,
            "grade": 1.0,
            "level": 1.0,
            "baseId": base_id,
            "exp": 0.0,
            "combinedPoint": 0.0,
            "purchasedVoiceId": "",
            "voice": str(source.get("voice") or ""),
            "skills": copy.deepcopy(skills),
            **provenance,
        }

    def _create_player(
        self,
        player_id: str,
        *,
        username: str = "",
        country: str = "",
        navigator_id: str = "",
        color_index: str = "",
    ) -> dict[str, Any]:
        player = self._default_state(player_id)
        country = country or DEFAULT_COUNTRY
        navigator_id = navigator_id or DEFAULT_NAVIGATOR
        player["entity"].update(
            {
                "created": True,
                "username": username,
                "country": country,
            }
        )
        player["navigator"] = {
            "id": navigator_id,
            "colorIndex": color_index or DEFAULT_COLOR,
        }
        common = self._table("beginning_equipment").get("common") or {}
        for resource in ("gold", "food", "wood", "iron", "credit"):
            player["resources"][resource]["amount"] = integer(common.get(resource, 0))
        player["characters"] = self._initial_characters(country)
        character_collection.record(player, player["characters"].values())
        player["counters"]["characterCount"] = len(player["characters"])
        return self._prepare_state(player, player_id)

    def _issue_login(
        self, account_key: str, token: str | None = None
    ) -> tuple[dict[str, Any], bool]:
        issued = self.session_store.issue(account_key, token=token)
        player_id = str(issued["playerId"])
        raw = self.load_state(player_id)
        existing = bool((raw.get("entity") or {}).get("created"))
        return issued, existing

    @staticmethod
    def _debug_login_key() -> str:
        """调试登录口令；为空则禁用，避免绕过网页账号密码。"""
        return str(os.environ.get("STUB_DEBUG_LOGIN_KEY") or "")

    def _debug_login_denied(
        self, api: str, params: dict[str, Any]
    ) -> dict[str, Any] | None:
        expected = self._debug_login_key()
        if not expected:
            return self._failure(api, "debug login disabled")
        if secrets.compare_digest(str(params.get("key") or "").encode(), expected.encode()):
            return None
        return self._failure(api, "debug login key mismatch")

    def dev_login(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        denied = self._debug_login_denied("debug/devLogin", params)
        if denied is not None:
            return denied
        username = str(params.get("username") or "").strip()
        if not username:
            return self._failure("debug/devLogin", "username is required")
        issued, existing = self._issue_login(username)
        return self._success(
            "debug/devLogin",
            {
                "succeeded": existing,
                "token": issued["token"],
                "playerId": issued["playerId"],
            },
        )

    def debug_login(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        denied = self._debug_login_denied("debug/debugLogin", params)
        if denied is not None:
            return denied
        username = str(params.get("username") or "").strip()
        if not username:
            return self._failure("debug/debugLogin", "username is required")
        issued, existing = self._issue_login(username)
        return self._success(
            "debug/debugLogin",
            {
                "succeeded": existing,
                "token": issued["token"],
                "playerId": issued["playerId"],
            },
        )

    def guest_login(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        login_hash = str(params.get("loginHash") or "").strip()
        if not login_hash:
            return self._failure("auth/guestLogin", "loginHash is required")
        issued, existing = self._issue_login(f"guest:{login_hash}")
        return self._success(
            "auth/guestLogin",
            {
                "isCreatedPlayer": existing,
                "loginHash": login_hash,
                "token": issued["token"],
                "playerId": issued["playerId"],
            },
        )

    def auth_login(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        key = str(params.get("sessionKey") or "").strip()
        if not key:
            return self._failure("auth/login", "sessionKey is required")
        issued, _existing = self._issue_login(f"passport:{key}")
        return self._success(
            "auth/login",
            {"succeeded": True, "token": issued["token"], "playerId": issued["playerId"]},
        )

    def game_login(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        token = str(params.get("token") or "").strip()
        if not token:
            return self._failure("auth/gameLogin", "invalid token")
        try:
            resolved = (
                session if session is not None else self.session_store.resolve(token)
            )
        except db.ConnectionPoolTimeout:
            raise
        except Exception:
            resolved = None
        if resolved is None:
            return self._failure("auth/gameLogin", "invalid token")
        player_id = str(resolved["playerId"])
        raw = self.load_state(player_id)
        existing = bool((raw.get("entity") or {}).get("created"))
        return self._success(
            "auth/gameLogin",
            {
                "succeeded": existing,
                "token": token,
                "playerId": player_id,
                "certifiedInternetCafe": False,
                "container": "none",
            },
        )

    def refresh_token(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        token = str(params.get("token") or "").strip()
        if not token:
            return self._failure("auth/refreshToken", "invalid token")
        try:
            resolved = (
                session if session is not None else self.session_store.resolve(token)
            )
        except db.ConnectionPoolTimeout:
            raise
        except Exception:
            resolved = None
        if resolved is None:
            return self._failure("auth/refreshToken", "invalid token")
        return self._success(
            "auth/refreshToken",
            {"token": token, "playerId": resolved["playerId"]},
        )

    def create_player(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        player_id = self._player_id(session)
        if not player_id:
            return self._failure("auth/createPlayer", "authentication required")
        username = str(params.get("username") or "").strip()
        country = str(params.get("countryId") or "").strip()
        navigator_id = str(params.get("navigatorId") or "").strip()
        color_index = str(params.get("colorIndex") or DEFAULT_COLOR).strip()
        if not username:
            return self._failure("auth/createPlayer", "username is required")
        known_countries = self._table("beginning_equipment")
        # 表缺失时不做白名单校验：国名集合本来来自客户端表，手里没有表就不能据此判非法。
        if known_countries and country not in known_countries:
            return self._failure("auth/createPlayer", "invalid countryId")
        navigators = self._table("navigator")
        if navigators and navigator_id not in navigators:
            return self._failure("auth/createPlayer", "invalid navigatorId")
        if not re.fullmatch(r"color[0-9]+", color_index):
            return self._failure("auth/createPlayer", "invalid colorIndex")
        invitation = params.get("invitationCode")
        if invitation is not None and (not isinstance(invitation, str) or invitation.strip()):
            from app.business.invitations import Invitations

            def new_player() -> dict:
                player = self._create_player(player_id, username=username, country=country,
                                             navigator_id=navigator_id, color_index=color_index)
                self._prepare_save(player)
                return player

            return Invitations(self).create(invitation, player_id, new_player)
        player, _dirty = self._load(player_id)
        # _create_player 会重建默认态，若不带回版本号，保存时会被乐观锁判成并发冲突。
        revision = int(player.get("_revision") or 0)
        if not player["entity"].get("created"):
            player = self._create_player(
                player_id,
                username=username,
                country=country,
                navigator_id=navigator_id,
                color_index=color_index,
            )
            player["_revision"] = revision
        try:
            self._save(player, player_id)
        except Exception as exc:
            if db.duplicate_player_name(exc):
                return self._failure("auth/createPlayer", "player name is already in use")
            raise
        return self._success("auth/createPlayer", {"playerId": player_id})

    def register_name(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        player_id = self._player_id(session)
        if not player_id:
            return self._failure("auth/registerName", "authentication required")
        username = str(params.get("username") or "").strip()
        if not username:
            return self._failure("auth/registerName", "username is required")
        player, _dirty = self._load(player_id)
        player["entity"]["username"] = username
        try:
            self._save(player, player_id)
        except Exception as exc:
            if db.duplicate_player_name(exc):
                # PC LoginEnvironment's registerName callback consumes the bool
                # and shows the native name-in-use dialog. errorReason is a
                # transport fault to WebApiClient, which bypasses that callback
                # and stops the game with the connection-interrupted dialog.
                return self._success("auth/registerName", {"succeeded": False})
            raise
        return self._success("auth/registerName", {"succeeded": True})

    def _session_player(
        self, api: str, session: dict[str, Any] | None, *, read_only: bool = False
    ) -> tuple[str, dict[str, Any], bool] | dict[str, Any]:
        player_id = self._player_id(session)
        if not player_id:
            return self._failure(api, "authentication required")
        player, dirty = (self._read_state(player_id) if read_only else self._load(player_id))
        return player_id, player, dirty

    @staticmethod
    def _next_stamp() -> str:
        stamp = dt.datetime.fromtimestamp(time.time() + 86400, tz=dt.timezone.utc)
        stamp = stamp.replace(hour=0, minute=0, second=0, microsecond=0)
        return (
            f"{stamp.year:04d}-{stamp.month:02d}-{stamp.day:02d}"
            f"T{stamp.hour}:{stamp.minute:02d}:{stamp.second:02d}+0000"
        )

    def _possession_limits(self, player: dict[str, Any], *, now: int | None = None) -> dict[str, dict[str, float]]:
        level = self._level_row(int(player["entity"].get("level") or 1))
        now = int(_now()) if now is None else now
        extensions = player.get("possessionExpansions", {})
        result = {}
        for key, field in (
            ("character", "maxCharacter"),
            ("equip", "maxEquip"),
            ("building", "maxBuilding"),
        ):
            cap = float(level.get(field) or 0)
            result[key] = {"base": cap, "creditExpireAt": 0.0, "result": cap}
            if key != "building" and isinstance(extensions, dict) and key in extensions:
                try:
                    slots, expiry = expansion_terms(extensions[key], key, now)
                except ValueError:
                    continue
                if slots:
                    result[key].update(credit=float(slots), creditExpireAt=float(expiry), result=cap + slots)
        return result

    def get_player_params(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        found = self._session_player("common/getPlayerParams", session, read_only=True)
        if isinstance(found, dict):
            return found
        player_id, player, dirty = found
        # The cached preparation already applied limits. Do not mutate the
        # immutable view; retain the legacy call for independent mutable loads.
        if not isinstance(player, ReadDict):
            self._apply_limits(player)
        navigator = player.get("navigator") or {}
        active = {
            "id": str(navigator.get("id") or ""),
            "colorIndex": str(navigator.get("colorIndex") or DEFAULT_COLOR),
        }
        next_stamp = login_stamps(self).next_stamp_date(player)
        payload = {
            "entity": _deep(player["entity"]),
            "actionPoints": _deep(player["actionPoints"]),
            "resources": _deep(player["resources"]),
            "navigators": {"activeNavigator": active},
            "loginStamp": {"nextStampDate": next_stamp},
            "nextStampDate": next_stamp,
            "kokudaka": int(player.get("kokudaka") or 0),
            "buildingCount": float(player["counters"].get("buildingCount") or 0),
            "characterCount": float(player["counters"].get("characterCount") or 0),
            "equipCount": float(player["counters"].get("equipCount") or 0),
            "errantryTimes": float(player["counters"].get("errantryTimes") or 0),
            "possessionLimits": self._possession_limits(player),
        }
        if dirty:
            self._save(player, player_id)
        return self._success("common/getPlayerParams", payload)

    def get_avatar_characters(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        found = self._session_player("deck/getAvatarCharacters", session, read_only=True)
        if isinstance(found, dict):
            return found
        _player_id, player, dirty = found
        requested = params.get("playerIds") or []
        if not isinstance(requested, list) or any(str(value) != _player_id for value in requested):
            return self._failure("deck/getAvatarCharacters", "other players' avatars are not implemented")
        if dirty:
            self._save(player, _player_id)
        avatar = (player["decks"].get("avatar") or {}).get("id")
        result = {}
        if avatar is not None:
            key = decks.character_id(avatar)
            record = player["characters"].get(key)
            if record is not None:
                result[key] = decks.character_wire(record)
        return response_shapes.success("deck/getAvatarCharacters", result)

    def get_character_collection(self, params: dict, session: dict | None) -> dict:
        player_id = self._player_id(session)
        if not player_id:
            return self._failure(character_collection.API, "authentication required")
        player, _ = self._read_state(player_id, prepare=False)
        return response_shapes.success(character_collection.API, character_collection.projection(player))

    def get_characters(self, params: dict[str, Any], session: dict[str, Any] | None) -> dict[str, Any]:
        found = self._session_player("common/getCharacters", session, read_only=True)
        if isinstance(found, dict):
            return found
        player_id, player, dirty = found
        if dirty:
            self._save(player, player_id)
        return {key: decks.character_wire(card) for key, card in player["characters"].items()}

    def get_select_characters(self, params: dict[str, Any], session: dict[str, Any] | None) -> dict[str, Any]:
        api = "common/getSelectCharacters"
        found = self._session_player(api, session, read_only=True)
        if isinstance(found, dict):
            return found
        player_id, player, dirty = found
        values = params.get("ids")
        if not isinstance(values, list):
            return self._failure(api, "ids must be an array")
        try:
            ids = [decks.character_id(value) for value in values]
        except ValueError as exc:
            return self._failure(api, str(exc))
        if any(key not in player["characters"] for key in ids):
            return self._failure(api, "character not owned")
        if dirty:
            self._save(player, player_id)
        return {key: decks.character_wire(player["characters"][key]) for key in ids}

    def get_event_statuses(self, params: dict[str, Any], session: dict[str, Any] | None) -> dict[str, Any]:
        # StatusView.isEventOpen checks key existence. No events are scheduled here.
        return response_shapes.success("common/getEventStatuses", {})

    def get_shop_sale(self, params: dict[str, Any], session: dict[str, Any] | None) -> dict[str, Any]:
        # PoliticShopSaleManager uses absent sale keys to select the normal shop.
        return response_shapes.success("common/getShopsale", {})

    def get_decks(self, params: dict[str, Any], session: dict[str, Any] | None) -> dict[str, Any]:
        api = "deck/getDecks"
        found = self._session_player(api, session, read_only=True)
        if isinstance(found, dict):
            return found
        player_id, player, dirty = found
        if not player["characters"]:
            return self._failure(api, "player has no characters")
        if dirty:
            self._save(player, player_id)
        payload = _deep(player["decks"])
        payload.update({"inheritPoint": float(player.get("inheritPoint") or 0),
                        "skillCoins": float(player.get("skillCoins") or 0),
                        # DeckMake.setDeckCard unboxes this unconditionally.
                        # Siege entry is not mounted; the local server has no active entry.
                        "isEntrySiege": False,
                        "possessionLimits": self._possession_limits(player)})
        return response_shapes.success(api, payload)

    def set_decks(self, params: dict[str, Any], session: dict[str, Any] | None) -> dict[str, Any]:
        api = "deck/setDecks"
        found = self._session_player(api, session)
        if isinstance(found, dict):
            return found
        player_id, player, _dirty = found
        try:
            value = decks.validate(params.get("decks"), player,
                                   self._level_row(int(player["entity"].get("level") or 1)))
            warning = decks.equipment_grade_warning(value, player, self.catalog.load)
        except (ValueError, TableError) as exc:
            return self._failure(api, str(exc))
        player["decks"] = value
        self._save(player, player_id)
        return warning

    def get_mission_states(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        found = self._session_player("politic/mission/getStatesFromAllMissions", session, read_only=True)
        if isinstance(found, dict):
            return found
        player_id, player, dirty = found
        try:
            mission_validation.validate_progress(player, self.missions.rows())
        except ValueError as exc:
            return self._failure("politic/mission/getStatesFromAllMissions", str(exc))
        states = dict(self.missions.baseline_states())
        states.update({str(key): str(value) for key, value in player["missions"].items()})
        unlock_bits = self._unlock_bits({**player, "missions": states})
        if dirty or player.get("unlockBits") != unlock_bits:
            # Cached views are immutable; the rare repair uses the original write path.
            player = _deep(player)
            player["missions"] = states
            player["unlockBits"] = unlock_bits
            self._save(player, player_id)
        return self._success("politic/mission/getStatesFromAllMissions", {"states": states})

    def _unlock_bits(self, player: dict[str, Any]) -> int:
        bits = DEFAULT_BUTTON_BITS | self.missions.unlock_bits(player["missions"])
        # Disabled original mission 503 cannot wake normally. A server-created
        # open-event eligibility receipt projects its compatibility permission;
        # base town permissions still come from missions, never cached bits.
        from app.business.gigantic_eligibility import unlocked
        if unlocked(player, bits):
            bits |= UNLOCK_BITS["unlockGiganticRaidBoss"]
        if integer(player["entity"].get("level", 1), 1) >= 10:
            bits |= SCREENSHOT_BIT
        # unlockBits is a derived cache, never a second source of permissions.
        return bits & WIRE_BUTTON_MASK

    def _allowed_unlock_request(self, player: dict[str, Any]) -> int:
        allowed = self._unlock_bits(player)
        rows = self.missions.rows()
        for code, row in rows.items():
            if (code != SYSTEM_MISSION
                    and mission_validation.state_of(player, rows, code) in ("locked", "opened")
                    and mission_validation.eligible(player, rows, code,
                        level_limit=self._table("defines").get("level_limit", {}).get("value"))):
                # phaseOpened queues getAcceptUnlocks BEFORE makeUpdateStatusList.
                # Acknowledge eligible accept flags, but commit them only when
                # changeState accepts the mission. This does not start a mission.
                allowed |= self.missions._bits(row.get("acceptUnlocks"))
        return allowed & WIRE_BUTTON_MASK

    def get_missions_in_progress(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        found = self._session_player(
            "politic/mission/getMissionsInProgress", session, read_only=True
        )
        if isinstance(found, dict):
            return found
        _player_id, player, _dirty = found
        try:
            mission_validation.validate_progress(player, self.missions.rows())
        except ValueError as exc:
            return self._failure("politic/mission/getMissionsInProgress", str(exc))
        missions = {
            mission_id: _deep(progress)
            for mission_id, progress in player["missionProgress"].items()
            if str((progress or {}).get("state") or "") != "closed"
        }
        missions[SYSTEM_MISSION] = {
            "state": "closed",
            "work0": self._unlock_bits(player),
            "timestamp": _now(),
        }
        return self._success(
            "politic/mission/getMissionsInProgress", {"missions": missions}
        )

    def set_working_value(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        found = self._session_player("politic/mission/setWorkingValue", session)
        if isinstance(found, dict):
            return found
        player_id, player, dirty = found
        api = "politic/mission/setWorkingValue"
        try:
            if not player["entity"].get("created"):
                raise ValueError("player must be created before unlocking functions")
            if params.get("missionId") != SYSTEM_MISSION:
                raise ValueError("non-system mission working values are not implemented")
            indexes, values = params.get("indexes"), params.get("values")
            if not isinstance(indexes, list) or not isinstance(values, list) or len(indexes) != 1 or len(values) != 1:
                raise ValueError("expected one system work0 value")
            if integer(indexes[0]) != 0:
                raise ValueError("unsupported system working index")
            requested = integer(values[0], 0, WIRE_BUTTON_MASK)
            if requested & ~self._allowed_unlock_request(player):
                raise ValueError("function unlock prerequisites are not satisfied or not implemented")
        except (ValueError, TypeError) as exc:
            return self._failure(api, str(exc))
        if dirty:
            player["unlockBits"] = self._unlock_bits(player)
            self._save(player, player_id)
        return self._success(api)

    def open_friend_tutorial(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        api = "friend/findFriendsAndSend"
        found = self._session_player(api, session)
        if isinstance(found, dict):
            return found
        player_id, player, _dirty = found
        rows = self.missions.rows()
        try:
            integer(params.get("friendMax"), 8, 8)
            mission_validation.validate_progress(player, rows)
            status = mission_validation.state_of(player, rows, FRIEND_TUTORIAL)
            opened = player.get("friendTutorialOpened") is True
            if (not player["entity"].get("created") or FRIEND_TUTORIAL not in rows
                    or not mission_validation.eligible(player, rows, FRIEND_TUTORIAL)
                    or (status != "accepted" and not (opened and status in ("finished", "closed")))):
                raise ValueError("friend tutorial must be accepted before opening")
        except ValueError as exc:
            return self._failure(api, str(exc))
        if not opened:
            player["friendTutorialOpened"] = True
            self._save(player, player_id)
        # The client completes the click condition even with zero rows. The
        # original automatic recipient selection rule is unverified.
        return response_shapes.success(api, {})

    def change_mission_state(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        found = self._session_player("politic/mission/changeState", session)
        if isinstance(found, dict):
            return found
        player_id, player, _dirty = found
        mission_ids = _parse_ids(params.get("missionIds"))
        states = _parse_ids(params.get("states"))
        if not mission_ids and params.get("missionId"):
            mission_ids = [str(params["missionId"])]
        if not states and params.get("state"):
            states = [str(params["state"])]
        api = "politic/mission/changeState"
        refusal = self._mission_refusal_payload(player, mission_ids)
        if not mission_ids or len(mission_ids) != len(states):
            return self._failure(api, "missionIds and states must be nonempty arrays of equal length", payload=refusal)
        if len(set(mission_ids)) != len(mission_ids):
            return self._failure(api, "duplicate mission ids", payload=refusal)
        out: dict[str, Any] = {}
        reward_total: dict[str, int] = {}
        inbox_total: dict[str, int] = {}
        changed = False
        for mission_id, new_state in zip(mission_ids, states):
            try:
                previous = mission_validation.transition(
                    player, self.missions.rows(), self._table("building"), mission_id, new_state,
                    level_limit=self._table("defines").get("level_limit", {}).get("value"),
                    default_map_name=self._default_main_map_name(player),
                )
            except (ValueError, TypeError) as exc:
                # _load returns a copy; failed batches never persist partial changes/rewards.
                return self._failure(api, str(exc), payload=refusal)
            progress = player["missionProgress"].setdefault(mission_id, {})
            progress.update({"state": new_state, "timestamp": _now()})
            changed = True
            reward: dict[str, float] = {}
            mission_inbox: dict[str, float] = {}
            if new_state == "closed" and previous != "closed":
                granted = player["missionRewards"].get(mission_id)
                if mission_id not in player["missionRewards"]:
                    reward_id = self.missions.clear_reward(mission_id)
                    if reward_id and reward_id not in self._table("reward01_politic"):
                        return self._failure(api, "mission reward table row is missing", payload=refusal)
                    try:
                        items, overflow = self._mission_reward(player, mission_id)
                    except ValueError as exc:
                        return self._failure(api, str(exc), payload=refusal)
                    granted = {"items": {str(key): int(value) for key, value in items.items()},
                               "toInbox": overflow}
                    if mission_id in TUTORIAL_CARD_REWARDS:
                        granted["charactersDelivered"] = True
                    player["missionRewards"][mission_id] = granted
                    for item_id, amount in items.items():
                        reward_total[item_id] = reward_total.get(item_id, 0) + amount
                    for item_id, amount in overflow.items():
                        inbox_total[item_id] = inbox_total.get(item_id, 0) + amount
                    reward = {str(item): float(amount) for item, amount in items.items()}
                    mission_inbox = {str(item): float(amount) for item, amount in overflow.items()}
            out[mission_id] = {**progress, "reward": reward, "toInbox": mission_inbox}
        player["unlockBits"] = self._unlock_bits(player)
        if changed:
            self._save(player, player_id)
        return self._success(
            "politic/mission/changeState",
            {
                "mission": out,
                "reward": {key: float(value) for key, value in reward_total.items()},
                "toInbox": {key: float(value) for key, value in inbox_total.items()},
            },
        )

    def _mission_refusal_payload(self, player: dict, mission_ids: list[str]) -> dict:
        # PC callbackChangeStatus clears isFreezing_. Returning no mission rows
        # on a refusal leaves the original task waiting forever for its reply.
        rows = self.missions.rows()
        return {"mission": {code: {**_deep(player["missionProgress"].get(code, {})),
                                  "state": mission_validation.state_of(player, rows, code),
                                  "reward": {}, "toInbox": {}}
                            for code in mission_ids if code in rows and code != SYSTEM_MISSION},
                "reward": {}, "toInbox": {}}

    def _mission_reward(
        self, player: dict[str, Any], mission_id: str
    ) -> tuple[dict[str, int], dict[str, int]]:
        items = self._mission_reward_items(mission_id, str(player["entity"].get("country") or ""))
        if mission_id in TUTORIAL_CARD_REWARDS:
            cards = self._tutorial_card_items(mission_id, items)
            self._tutorial_card_sources(cards)
        overflow = self._grant_items(player, items, issuance_id=f"politic-mission:{mission_id}",
                                     reference=mission_id)
        return items, overflow

    def _mission_reward_items(self, mission_id: str, country: str) -> dict[str, int]:
        reward_id = self.missions.clear_reward(mission_id)
        if not reward_id:
            return {}
        row = self._table("reward01_politic").get(reward_id) or {}
        raw: dict[str, int] = {}
        groups = set()
        fixed_reward = TUTORIAL_CARD_REWARDS.get(mission_id)
        allowed_groups = tuple("ABCDEFG"[:fixed_reward[0]]) if fixed_reward else ()
        for index in range(1, 11):
            item_id = str(row.get(f"itemId{index}") or "")
            if not item_id or item_id == "none":
                continue
            if int(row.get(f"ratio{index}max") or 0) <= 0:
                continue
            amount = int(row.get(f"count{index}min") or 0)
            if fixed_reward:
                group = row.get(f"group{index}")
                if (group not in allowed_groups or group in groups
                        or row.get(f"ratio{index}min") != row.get(f"ratio{index}max")
                        or amount <= 0 or row.get(f"count{index}max") != amount):
                    raise ValueError("no stub response: unsupported tutorial card reward distribution")
                groups.add(group)
            if amount > 0:
                raw[item_id] = raw.get(item_id, 0) + amount
        if fixed_reward and len(raw) != fixed_reward[0]:
            raise ValueError("no stub response: incomplete tutorial card reward")
        return self._resolve_country_rewards(raw, country)

    @staticmethod
    def _tutorial_card_items(mission_id: str, items: dict[str, int]) -> dict[str, int]:
        cards = {key: count for key, count in items.items() if key.startswith("item01_")}
        if (len(cards) != TUTORIAL_CARD_REWARDS[mission_id][1]
                or any(count != 1 for count in cards.values())):
            raise ValueError("no stub response: unsupported tutorial card reward")
        return cards

    def _tutorial_card_sources(self, items: dict[str, int]) -> dict[str, tuple[str, dict]]:
        # Keep the stricter tutorial contract for direct AND parcel delivery.
        item_table, character_table = self._table("item01"), self._table("character")
        sources = {}
        for item_id in items:
            item = item_table.get(item_id) or {}
            if item.get("category") != "character" or item.get("enable") is not True:
                raise ValueError("no stub response: invalid tutorial card item")
            base = item.get("parameterId")
            source = character_table.get(base) or {}
            if (not isinstance(base, str) or source.get("id") != base
                    or not isinstance(source.get("voice"), str)
                    or any(type(source.get(stat)) is not int for stat in ("atk", "def", "int"))):
                raise ValueError("no stub response: missing tutorial character data")
            sources[item_id] = (base, source)
        return sources

    def _grant_tutorial_cards(self, player: dict, items: dict[str, int]) -> None:
        owned = player["characters"]
        stored = player.get("storedCharacters", {})
        if not isinstance(stored, dict):
            raise ValueError("no stub response: invalid stored character data")
        limit = self._possession_limits(player)["character"]["result"]
        if len(owned) + len(items) > limit:
            raise ValueError("no stub response: insufficient space for tutorial cards")
        last_id = max((int(decks.character_id(key)) for key in owned.keys() | stored.keys()), default=0)
        last_id = max(last_id, integer(player.get(decks.CHARACTER_DEBUG_HIGH_WATER, 0)))
        granted = {}
        for offset, (item_id, (base, source)) in enumerate(self._tutorial_card_sources(items).items(), 1):
            granted[decks.character_id(last_id + offset)] = self._new_character(
                base, source, issuance=CardIssuance(CardChannel.MISSION, item_id))
        owned.update(granted)
        character_collection.record(player, granted.values())
        player[decks.CHARACTER_DEBUG_HIGH_WATER] = last_id + len(granted)
        player["counters"]["characterCount"] = len(owned)

    def _restore_tutorial_card_rewards(self, player: dict) -> None:
        receipts = player.get("missionRewards")
        if not isinstance(receipts, dict):
            return
        for mission_id in TUTORIAL_CARD_REWARDS.keys() & receipts.keys():
            self._restore_tutorial_cards(player, mission_id, receipts[mission_id])

    def _restore_tutorial_cards(self, player: dict, mission_id: str, receipt: dict) -> None:
        if (not isinstance(receipt, dict) or receipt.get("charactersDelivered")
                or mission_validation.state_of(player, self.missions.rows(), mission_id) != "closed"):
            return
        inventory = player["items"]
        try:
            items = self._mission_reward_items(mission_id, str(player["entity"].get("country") or ""))
            cards = self._tutorial_card_items(mission_id, items)
            if (receipt.get("items") != items
                    or any(type(inventory.get(key)) is not int or inventory[key] < amount for key, amount in cards.items())):
                return
            self._grant_tutorial_cards(player, cards)
        except ValueError:
            # Keep the original balances and retry after the tables or capacity are restored.
            return
        for key, amount in cards.items():
            balance = inventory[key] - amount
            if balance:
                inventory[key] = balance
            else:
                del inventory[key]
        receipt["charactersDelivered"] = True

    def _resolve_country_rewards(
        self, items: dict[str, int], country: str
    ) -> dict[str, int]:
        country_rows = self._table("reward99_country")
        result: dict[str, int] = {}
        for item_id, amount in items.items():
            mapped = item_id
            if item_id.startswith("country_") and item_id.endswith("_self"):
                row = country_rows.get(item_id[:-5]) or {}
                candidate = str(row.get(country) or "")
                if candidate and candidate != "none":
                    mapped = candidate
            result[mapped] = result.get(mapped, 0) + int(amount)
        return result

    def _grant_items(self, player: dict[str, Any], items: dict[str, int], *,
                     issuance_id: str, reference: str) -> dict[str, int]:
        """Fit each asset, then stage only excess in the existing inbox ledger.

        The draft, mission receipt and parcel are committed by the one caller
        save. ItemDelivery allocates real card IDs; SocialInboxServices owns
        parcel validation/provenance/tombstones. No second inventory is built.
        """
        from app.business.reward_delivery import RewardDelivery
        from app.business.production_inventory import SOULS
        from app.business.social_inbox_services import SocialInboxServices

        candidate = _deep(player)
        if issuance_id in candidate.get("socialInboxIssuances", {}).get("grants", {}):
            raise ValueError("no stub response: mission reward receipt requires repair")
        issuance = CardIssuance(CardChannel.MISSION, reference)
        delivery = RewardDelivery(self, issuance=issuance)
        overflow = {}
        for item_id, amount in items.items():
            amount = integer(amount, 1)
            # RewardProcessor.parameterTables/updateExp: this parameter adds
            # player experience; it is neither currency nor an inventory item.
            if item_id == "item11_0000501":
                candidate["entity"]["exp"] = integer(candidate["entity"].get("exp", 0)) + amount
                continue
            resource = ITEM_TO_RESOURCE.get(item_id)
            if item_id.startswith("item11_00008"):
                resource = "credit"
            if resource:
                box = candidate["resources"][resource]
                balance = integer(box.get("amount", 0))
                maximum = integer(box.get("maxAmount"), -1)
                accepted = amount if maximum < 0 else min(amount, max(0, maximum - balance))
                box["amount"] = integer(balance + accepted)
            elif item_id in SOULS:
                souls, key = candidate.setdefault("souls", {}), SOULS[item_id]
                maximum = integer(self._table("defines").get("soul_limit", {}).get("value"), 1)
                balance = integer(souls.get(key, 0))
                accepted = min(amount, max(0, maximum - balance))
                souls[key] = integer(balance + accepted)
            elif item_id.startswith(("item01_", "item16_")):
                delivery.validate({item_id: amount})
                kind = delivery.category(item_id)
                if kind not in ("character", "equip"):
                    raise ValueError("invalid mission card category")
                inventory = "characters" if kind == "character" else "equips"
                limit = integer(self._possession_limits(candidate)[kind]["result"])
                accepted = min(amount, max(0, limit - len(candidate.get(inventory, {}))))
                if accepted:
                    delivery.deliver(candidate, item_id, accepted)
            else:
                candidate["items"][item_id] = integer(integer(candidate["items"].get(item_id, 0)) + amount)
                accepted = amount
            if accepted < amount:
                overflow[item_id] = amount - accepted
        if overflow:
            SocialInboxServices(self).stage_parcel(candidate, issuance_id=issuance_id,
                source={"kind": "gameplay", "authority": "politic/mission/changeState", "reference": reference},
                rewards=overflow, created_time=_now(), card_issuance=issuance)
        player.clear()
        player.update(candidate)
        return overflow

    def _draft_amounts(self, player: dict[str, Any]) -> dict[str, float]:
        amounts = {
            str(draft_id): float(amount)
            for draft_id, amount in player.get("drafts", {}).items()
            if int(amount or 0) > 0
        }
        items = self._table("item04")
        for item_id, amount in player.get("items", {}).items():
            row = items.get(item_id) or {}
            draft_id = str(row.get("parameterId") or "")
            if row.get("category") == "draft" and draft_id and int(amount or 0) > 0:
                amounts[draft_id] = amounts.get(draft_id, 0.0) + float(amount)
        return amounts

    def get_drafts(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        found = self._session_player("politic/building/getDrafts", session, read_only=True)
        if isinstance(found, dict):
            return found
        _player_id, player, dirty = found
        if dirty:
            self._save(player, _player_id)
        return {
            draft_id: {"amount": float(amount)}
            for draft_id, amount in self._draft_amounts(player).items()
        }

    def get_build_counts(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        found = self._session_player(
            "politic/building/getBuildCounts", session, read_only=True
        )
        if isinstance(found, dict):
            return found
        _player_id, player, dirty = found
        counts: dict[str, float] = {}
        for record in player["buildings"].values():
            if str(record.get("status") or "") == "building":
                continue
            type_id = str(record.get("buildingTypeId") or "")
            if type_id:
                counts[type_id] = counts.get(type_id, 0.0) + 1.0
        if dirty:
            self._save(player, _player_id)
        return self._success("politic/building/getBuildCounts", {"type": counts})

    def _default_main_map_name(self, player: dict[str, Any]) -> str:
        country = player["entity"].get("country")
        name = self._table("country_setting").get(country, {}).get("defaultMapName")
        # All 47 recovered PC country rows use 城. Partial catalogs may omit the table.
        return name if isinstance(name, str) and name else "城"

    def _map_state(self, player: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        width, height = self._map_size(player)
        occupied = {
            str(coord): str(instance_id)
            for coord, instance_id in player["occupiedGrids"].items()
        }
        navigator = player.get("navigator") or {}
        active = {
            "id": str(navigator.get("id") or ""),
            "colorIndex": str(navigator.get("colorIndex") or DEFAULT_COLOR),
        }
        building_groups = {
            "buildings": _deep(player["buildings"]),
            "producings": _deep(player["produce"]),
        }
        map_data = {
            "size": {"width": float(width), "height": float(height)},
            "occupiedGrids": occupied,
            "name": mission_validation.main_map_name(player, self._default_main_map_name(player)),
        }
        return map_data, building_groups

    def get_map_data(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        found = self._session_player("politic/map/getMapData", session, read_only=True)
        if isinstance(found, dict):
            return found
        player_id, player, dirty = found
        if isinstance(player, ReadDict):
            # restore() can initialize automatic timers. Isolate exactly its
            # mutable subtrees plus _save's AP timers; immutable history remains
            # intact and is fully serialized if restoration actually writes.
            player = {**player, **{key: _deep(player[key]) for key in (
                "buildings", "produce", AutomaticProduction.PLAN_KEY, "actionPoints") if key in player}}
        try:
            dirty = self.automatic_production.restore(player) or dirty
        except ValueError as exc:
            return self._failure("politic/map/getMapData", str(exc))
        map_data, building_groups = self._map_state(player)
        navigator = player.get("navigator") or {}
        active = {
            "id": str(navigator.get("id") or ""),
            "colorIndex": str(navigator.get("colorIndex") or DEFAULT_COLOR),
        }
        payload = {
            "map": map_data,
            "occupiedGrids": map_data["occupiedGrids"],
            "buildings": _deep(player["buildings"]),
            "producings": _deep(player["produce"]),
            "buildingEvents": {},
            "tasks": {
                "buildings": _deep(player["buildings"]),
                "producings": _deep(player["produce"]),
            },
            "navigators": {
                "activeNavigator": active,
                "expiredNavigators": {},
            },
            "expiredNavigators": {},
            "deployedMapKey": str(player["entity"].get("currentMapKey") or "map001"),
            "currentMapId": 0.0,
            "buildingCount": float(len(player["buildings"])),
            "actionPoints": _deep(player["actionPoints"]),
            "resources": _deep(player["resources"]),
            "possessionLimits": self._possession_limits(player),
        }
        if dirty:
            self._save(player, player_id)
        return self._success("politic/map/getMapData", payload)

    def _building_cells(self, player: dict[str, Any]) -> set[tuple[int, int]]:
        cells: set[tuple[int, int]] = set()
        buildings = self._table("building")
        for record in player["buildings"].values():
            if record.get("deployedMapKey") != player["entity"].get("currentMapKey"):
                continue
            row = buildings.get(record.get("buildingTypeId") or "") or {}
            try:
                width, height = map(int, (row.get("size") or [1, 1])[:2])
            except (TypeError, ValueError):
                width = height = 1
            x = int(record.get("x") or 0)
            y = int(record.get("y") or 0)
            cells.update(
                (dx, dy)
                for dx in range(x - width + 1, x + 1)
                for dy in range(y - height + 1, y + 1)
            )
        return cells

    def _consume_draft(self, player: dict[str, Any], draft_id: str) -> None:
        direct = int(player["drafts"].get(draft_id) or 0)
        if direct > 0:
            if direct == 1:
                player["drafts"].pop(draft_id, None)
            else:
                player["drafts"][draft_id] = direct - 1
            return
        item_rows = self._table("item04")
        for item_id, amount in list(player["items"].items()):
            row = item_rows.get(item_id) or {}
            if row.get("parameterId") != draft_id or int(amount or 0) <= 0:
                continue
            if int(amount) == 1:
                player["items"].pop(item_id, None)
            else:
                player["items"][item_id] = int(amount) - 1
            return

    def _build_from_draft(
        self,
        player: dict[str, Any],
        draft_id: str,
        position: tuple[int, int],
        *,
        completed: bool,
    ) -> dict[str, Any] | None:
        draft = self._table("draft").get(draft_id) or {}
        building_type = str(draft.get("buildType") or "")
        row = self._table("building").get(building_type) or {}
        if not draft or not row:
            return None
        if (not player["entity"].get("created")
                or player["entity"].get("currentMapKey") != "map001"
                or row.get("map0") is not True):
            return None
        capacity = self._possession_limits(player)["building"]["result"]
        if len(player["buildings"]) >= capacity:
            return None
        # Original immediate decorations (including roads) do not spend PP.
        point_cost = 0 if draft.get("immediateBuild") is True else 1
        if int(player["actionPoints"]["politicPoint"].get("point") or 0) < point_cost:
            return None
        if bool(draft.get("isConsume")) and not self._draft_amounts(player).get(draft_id):
            return None
        x, y = position
        width, height = self._map_size(player)
        try:
            size_x, size_y = map(int, (row.get("size") or [1, 1])[:2])
        except (TypeError, ValueError):
            size_x = size_y = 1
        cells = {
            (dx, dy)
            for dx in range(x - size_x + 1, x + 1)
            for dy in range(y - size_y + 1, y + 1)
        }
        if (
            x - size_x + 1 < 0
            or y - size_y + 1 < 0
            or x >= width
            or y >= height
            or cells & self._building_cells(player)
        ):
            return None
        costs = list(zip(row.get("costTypes") or [], row.get("costAmounts") or []))
        for resource, amount in costs:
            box = player["resources"].get(resource)
            if box is None or int(amount or 0) < 0 or int(box.get("amount") or 0) < int(amount or 0):
                return None
        for resource, amount in costs:
            box = player["resources"].get(resource)
            if box is not None:
                box["amount"] = int(box.get("amount") or 0) - int(amount or 0)
        instance_id = int(player["counters"].get("nextBuildingId") or 1)
        player["counters"]["nextBuildingId"] = instance_id + 1
        record = {
            "instanceId": instance_id,
            "buildingTypeId": building_type,
            "level": 1,
            "exp": 0,
            "x": x,
            "y": y,
            "deployedMapKey": str(player["entity"].get("currentMapKey") or "map001"),
            "status": "none" if completed else "building",
            "remainedClickCount": 0 if completed else int(draft.get("progressCount") or 0),
            "durability": int(row.get("durability") or 10001),
        }
        player["buildings"][str(instance_id)] = record
        player["occupiedGrids"][_coord_key(x, y)] = str(instance_id)
        player["counters"]["buildingCount"] = len(player["buildings"])
        if bool(draft.get("isConsume")):
            self._consume_draft(player, draft_id)
        point = player["actionPoints"].setdefault(
            "politicPoint", {"point": 0, "maxPoint": 0, "confirmTime": 0.0}
        )
        point["point"] = int(point.get("point") or 0) - point_cost
        if completed:
            self.automatic_production.activate(player, str(instance_id))
            remember_shop_unlocks(player, {building_type: row}, [record])
        return record

    def submit_build_task(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        return self._submit_build("politic/task/submitBuildTask", params, session, False)

    def submit_build_and_complete(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        return self._submit_build(
            "politic/task/submitBuildAndComplete", params, session, True
        )

    def _submit_build(
        self,
        api: str,
        params: dict[str, Any],
        session: dict[str, Any] | None,
        completed: bool,
    ) -> dict[str, Any]:
        found = self._session_player(api, session)
        if isinstance(found, dict):
            return found
        player_id, player, _dirty = found
        position = _coord(params.get("originCoord"))
        if position is None:
            return self._failure(api, "originCoord is required")
        try:
            record = self._build_from_draft(
                player,
                str(params.get("draftId") or ""),
                position,
                completed=completed,
            )
        except ValueError as exc:
            return self._failure(api, str(exc))
        if record is None:
            return self._failure(api, "draft, coordinates, or resources are invalid")
        self._save(player, player_id)
        return self._success(
            api,
            {
                "buildingId": str(record["instanceId"]),
                "building": _deep(record),
                "buildingCount": float(len(player["buildings"])),
                "kokudaka": float(player["kokudaka"]),
                "autoProducings": {str(record["instanceId"]): _deep(player["produce"][str(record["instanceId"])])}
                    if str(record["instanceId"]) in player["produce"] else {},
            },
        )

    def _find_building(
        self, player: dict[str, Any], value: Any
    ) -> tuple[str, dict[str, Any]] | tuple[None, None]:
        building_id = str(value or "")
        if building_id in player["buildings"]:
            return building_id, player["buildings"][building_id]
        for key, record in player["buildings"].items():
            if str(record.get("instanceId")) == building_id:
                return key, record
        return None, None

    def progress_build_task(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        found = self._session_player("politic/task/progressBuildTask", session)
        if isinstance(found, dict):
            return found
        player_id, player, _dirty = found
        key, record = self._find_building(player, params.get("buildingId"))
        if record is None:
            return self._failure("politic/task/progressBuildTask", "building not found")
        if (record.get("deployedMapKey") != player["entity"].get("currentMapKey")
                or player["entity"].get("currentMapKey") != "map001"
                or record.get("status") != "building" or str(key) in player["produce"]):
            return self._failure("politic/task/progressBuildTask", "building is not under construction on the current map")
        remaining = integer(record.get("remainedClickCount"))
        if remaining <= 0:
            return self._failure("politic/task/progressBuildTask", "construction is already ready for completion")
        points = player["actionPoints"]["politicPoint"]
        if integer(points.get("point")) < 1:
            return self._failure("politic/task/progressBuildTask", "insufficient politic points for construction")
        remaining -= 1
        points["point"] -= 1
        record["remainedClickCount"] = remaining
        self._save(player, player_id)
        return self._success(
            "politic/task/progressBuildTask",
            {
                "buildings": {str(key): _deep(record)},
                "autoProducings": {},
                "producings": {},
                "remainedClickCount": remaining,
                "now": _now(),
            },
        )

    def complete_tasks(
        self, params: dict[str, Any], session: dict[str, Any] | None
    ) -> dict[str, Any]:
        found = self._session_player("politic/task/completeTasks", session)
        if isinstance(found, dict):
            return found
        player_id, player, _dirty = found
        completed: dict[str, Any] = {}
        changed = False
        try:
            requested = self.tutorial_production.ids(params.get("buildingIds"))
            production_ids = []
            inactive_ids = []
            for value in requested:
                key, record, row = self.tutorial_production.owned(player, value)
                if str(key) in player["produce"] or record.get("status") == "producing":
                    if row.get("produceType") == "friend":
                        raise ValueError("this production can only be collected by a visiting friend")
                    production_ids.append(key)
                elif record.get("status") != "building":
                    inactive_ids.append(key)
            if production_ids and inactive_ids:
                raise ValueError("production batch changed; reload the map before harvesting")
            harvested = self.production_batch.harvest(player, production_ids)
        except ValueError as exc:
            return self._failure("politic/task/completeTasks", str(exc))
        changed = bool(harvested)
        try:
            ready = [record for value in requested
                     for key, record in [self._find_building(player, value)]
                     if record is not None and record.get("status") == "building"
                     and integer(record.get("remainedClickCount")) == 0]
            points = player["actionPoints"]["politicPoint"]
            if integer(points.get("point")) < len(ready):
                raise ValueError("insufficient politic points for construction completion")
            points["point"] -= len(ready)
            for value in requested:
                key, record = self._find_building(player, value)
                if record is None or str(record.get("status") or "") != "building":
                    continue
                if int(record.get("remainedClickCount") or 0) > 0:
                    continue
                record["status"] = "none"
                record["remainedClickCount"] = 0
                self.automatic_production.activate(player, str(key))
                completed[str(key)] = _deep(record)
                changed = True
        except ValueError as exc:
            return self._failure("politic/task/completeTasks", str(exc))
        if completed:
            remember_shop_unlocks(player, self._table("building"), completed.values())
        if changed:
            self._save(player, player_id)
        return self._success(
            "politic/task/completeTasks",
            {
                "buildings": {**completed, **{key: entry["building"] for key, entry in harvested.items()}},
                "autoProducings": {key: _deep(player["produce"][key]) for key in (*completed, *harvested)
                                   if key in player["produce"]},
                "producings": harvested,
                "buildingCount": float(len(player["buildings"])),
                "kokudaka": float(player.get("kokudaka") or 0),
                "characters": {},
                "equips": {},
                "completeCount": float(len(completed) + len(harvested)),
                "errno": 0.0,
                "now": _now(),
            },
        )
