"""Reversible timer acceleration for the local PC's AccelerateProduce button."""
from __future__ import annotations

from app import environment, state
from app.business import response_shapes
from app.business.city_services import CityServices
from app.business.player_services import integer


API = "debug/debugAccelerateProduceTask"
NAMESPACE = "local_production_debug_v1"
MAX_TIME = 9007199254740991


def enabled() -> bool:
    return environment.identity().get("environment") == "local-test"


class LocalProductionDebug(CityServices):
    def apply(self, player_id: str) -> dict:
        key = (NAMESPACE, player_id)
        with state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
            player, record = unit.players[player_id], unit.records[key] or {}
            current_map = self.current_map(player)
            if record.get("active"):
                return record["changes"]
            changes = {}
            for building_id, task in player["produce"].items():
                building = player["buildings"].get(building_id, {})
                if building.get("deployedMapKey") != current_map or building.get("status") != "producing":
                    continue
                engine = self.service._production_for(player, building_id)
                now = engine.now()
                if integer(task.get("dueTime"), 0, MAX_TIME) <= now:
                    continue
                _, row, plan, task = engine.active(player, building_id)
                changes[building_id] = {
                    "before": task["dueTime"], "after": float(now), "generation": plan["generation"],
                    "label": row.get("name"), "x": building.get("x"), "y": building.get("y"),
                }
                task["dueTime"] = plan["dueTime"] = float(now)
            if changes:
                unit.records[key] = {"_revision": record.get("_revision", 0), "active": True, "changes": changes}
        return changes

    def finish(self, player_id: str, *, restore: bool) -> None:
        key = (NAMESPACE, player_id)
        with state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
            player, record = unit.players[player_id], unit.records[key]
            if not record or not record.get("active"):
                raise ValueError("当前没有可结束的生产加速。")
            if restore:
                for building_id, change in record["changes"].items():
                    try:
                        engine = self.service._production_for(player, building_id)
                        _, _, plan, task = engine.active(player, building_id)
                        if (plan["generation"] != change["generation"] or task["dueTime"] != change["after"]):
                            raise ValueError("timer changed")
                    except ValueError as exc:
                        raise ValueError("本批生产有收获或变动，已保留存档和记录。") from exc
                    task["dueTime"] = plan["dueTime"] = change["before"]
            unit.records[key] = {"_revision": record["_revision"], "active": False}

    def request(self, params: dict, session: dict | None) -> dict:
        player_id = self.service._player_id(session)
        if not enabled() or not player_id:
            return self.service._failure(API, "需要登录本地测试服。")
        try:
            self.apply(player_id)
        except ValueError as exc:
            return self.service._failure(API, str(exc))
        return response_shapes.success(API)


def register(registry, gameplay) -> None:
    if enabled():
        registry.register(API, gameplay._guard(API, LocalProductionDebug(gameplay).request))
