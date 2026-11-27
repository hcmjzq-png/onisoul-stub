"""Client-defined batch start and harvest for the mounted production engines.

PoliticFSMCollectiveProduce charges one PP per start. PoliticFSMAutoHarvest
charges one PP for a single production, otherwise the original defines value.
The mounted path remains all-or-nothing for the original PC callback. Explicit
partial settlement is an opt-in service API until both RPC and PC are adapted.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass

from app.business.city_production_rules import harvest_display_point_cost
from app.business.city_services import CityServices
from app.business.player_services import integer
from app.business.production_inventory import HarvestCapacityError, harvest_capacity_error


@dataclass
class PartialHarvest:
    """Internal result; not safe to pass to the legacy completeTasks callback."""

    harvested: dict
    retained: dict
    point_cost: int

    def payload(self, player: dict) -> dict:
        """Pure projection for a future capacity-aware RPC/client integration.

        Original fields keep their original meanings. retainedProducings,
        usedPoint and message are local extensions (待验证), never fake rewards.
        """
        return {
            "producings": copy.deepcopy(self.harvested),
            "buildings": {key: copy.deepcopy(entry["building"])
                          for key, entry in self.harvested.items()},
            "autoProducings": {key: copy.deepcopy(player["produce"][key])
                               for key in self.harvested if key in player["produce"]},
            "retainedProducings": copy.deepcopy(self.retained),
            "completeCount": float(len(self.harvested)),
            "usedPoint": float(self.point_cost),
            "message": (f"已收获{len(self.harvested)}栋；仓库容量不足的{len(self.retained)}栋保留原产量，"
                        "腾出仓库后可再次收获。" if self.retained else f"已收获{len(self.harvested)}栋。"),
        }


class ProductionBatch(CityServices):
    def start(self, player: dict, params: dict) -> dict:
        keys = self.ids(params.get("buildingIds"))
        codes = params.get("productIds")
        if not isinstance(codes, list) or len(codes) != len(keys):
            raise ValueError("productIds must match buildingIds")
        candidate = copy.deepcopy(player)
        output, now = {}, None
        for key, code in zip(keys, codes):
            engine = self.service._production_for(candidate, key, code)
            result = engine.start(candidate, {"buildingId": key, "productId": code})
            output[key] = copy.deepcopy(candidate["produce"][key])
            if now is None:
                now = result["now"]
        player.clear()
        player.update(candidate)
        return {"producings": output, "now": now}

    def harvest(self, player: dict, keys: list[str]) -> dict:
        # PoliticFSMAutoHarvest calls endAutoHarvest on EVERY requested ID;
        # StateManualProduce clears its task even when absent from producings.
        # Keep this mounted entry atomic until that consumer filters successes.
        return self._harvest(player, keys, partial=False).harvested

    def harvest_partial(self, player: dict, keys: list[str]) -> PartialHarvest:
        """Opt-in: collect whole buildings that fit; retain capacity failures.

        Caller owns the player lock/CAS and must use payload() with an adapted
        consumer. Charge the original requested-batch PP price once, only if a
        building settles. No persistence or RPC registration is performed here.
        """
        return self._harvest(player, keys, partial=True)

    def _harvest(self, player: dict, keys: list[str], *, partial: bool) -> PartialHarvest:
        if not keys:
            return PartialHarvest({}, {}, 0)
        keys = self.ids(keys)
        cost = harvest_display_point_cost(len(keys), self.table("defines"))
        points = player["actionPoints"]["politicPoint"]
        if integer(points.get("point")) < cost:
            raise ValueError("insufficient politic points for harvest")
        candidate = copy.deepcopy(player)
        output, retained = {}, {}
        for key in keys:
            # A failed building must not mutate the shared draft, even if its
            # engine computes an automatic reward or collaborator XP first.
            attempt = copy.deepcopy(candidate) if partial else candidate
            engine = self.service._production_for(attempt, key)
            try:
                collected = engine.harvest(attempt, [key], point_cost=0)
            except ValueError as exc:
                if not harvest_capacity_error(exc):
                    raise
                if not partial:
                    raise HarvestCapacityError(
                        f"仓库容量不足，建筑{key}暂不能收获；本批未扣内政点，全部产量保留。"
                        "请腾出仓库后重试，或单独收获其他建筑。") from exc
                retained[key] = {"producing": copy.deepcopy(candidate["produce"][key]),
                                 "reason": str(exc)}
                continue
            output.update(collected)
            candidate = attempt
        if not output:
            raise HarvestCapacityError("仓库容量不足，本批建筑均无法收获；未扣内政点，全部产量保留，腾出仓库后可重试。")
        candidate["actionPoints"]["politicPoint"]["point"] -= cost
        player.clear()
        player.update(candidate)
        return PartialHarvest(output, retained, cost)
