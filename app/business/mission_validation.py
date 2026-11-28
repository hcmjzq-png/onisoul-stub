"""Server checks for verified mission predicates, without trusting client work values."""
from __future__ import annotations

from time import time

from app.business.mission_chain import FRIEND_TUTORIAL, STATE_TO_LETTER, SYSTEM_MISSION


def state_of(player: dict, rows: dict, code: str) -> str:
    index = str((rows.get(code) or {}).get("index"))
    letter = player["missions"].get(index, "L")
    return next((state for state, value in STATE_TO_LETTER.items() if value == letter), "locked")


def main_map_name(player: dict, default: str) -> str:
    names = player.get("mapNames")
    override = names.get("0") if isinstance(names, dict) else None
    return override if isinstance(override, str) and override else default


def eligible(player: dict, rows: dict, code: str, *, level_limit=None) -> bool:
    row = rows[code]
    func = row.get("bootCheckFunc")
    if func == "none":
        return True
    if func == "clear_mission" and isinstance(row.get("bootCheckData"), list):
        return all(target in rows and state_of(player, rows, target) == "closed"
                   for target in row["bootCheckData"])
    if func == "player_level":
        from app.business.player_services import integer

        data = row.get("bootCheckData")
        if (not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], str)
                or not 0 < len(data[0]) <= 10 or not data[0].isascii() or not data[0].isdigit()):
            return False
        try:
            required = integer(int(data[0]), 1)
            # PoliticMissionProgressList.checkPlayerLevel: required <= level,
            # and required is strictly below Defines.levelLimit.
            return required <= integer(player["entity"].get("level"), 1) and required < integer(level_limit, 1)
        except (ValueError, TypeError, KeyError):
            return False
    return False


def validate_progress(player: dict, rows: dict) -> None:
    """Active summary entries must be restorable by the original client.

    Do not invent timestamps/work values or silently restart accepted missions.
    The narrowly identified old seed defect has a separate preview/repair tool.
    """
    by_index = {str(int(row["index"])): code for code, row in rows.items()}
    details = player.get("missionProgress", {})
    for index, letter in player["missions"].items():
        if letter not in ("O", "A", "F"):
            continue
        code = by_index.get(str(index))
        detail = details.get(code)
        if not isinstance(detail, dict) or STATE_TO_LETTER.get(detail.get("state")) != letter:
            raise ValueError("no stub response: active mission summary/progress mismatch; audit the saved mission")
    for code, detail in details.items():
        if code == SYSTEM_MISSION:
            continue
        if not isinstance(detail, dict) or code not in rows:
            raise ValueError("no stub response: invalid saved mission progress")
        if state_of(player, rows, code) != detail.get("state"):
            raise ValueError("no stub response: mission progress/summary mismatch; audit the saved mission")


def _story_location(grade: str, level: str, target: str) -> tuple[int, int]:
    # PC parses target but does not use it as an area/step selector.
    values = ("0" if grade == "any" else grade, level, target)
    if any(not isinstance(value, str) or not value.isascii() or not value.isdecimal()
           or len(value) > 10 for value in values):
        raise ValueError("invalid story mission location")
    quest, chapter, _ = map(int, values)
    return quest, chapter


def _measure(player: dict, rows: dict, buildings: dict, kind: str, grade: str, level: str, target: str, code: str,
             *, default_map_name: str | None = None) -> int:
    if kind in ("checkMyTownName", "checkMyProfile"):
        if (grade, level, target) != ("any", "any", ""):
            raise ValueError("unsupported profile mission parameters")
        if kind == "checkMyProfile":
            # PC PoliticMissionConditionOne.cs:314-322; do not trust workN.
            message = (player.get("selfIntroduction") or {}).get("message")
            return int(isinstance(message, str) and message != "")
        # PC :298-311 compares map 0 with country_setting.defaultMapName.
        # An absent saved override still means the original default town name.
        if not isinstance(default_map_name, str) or not default_map_name:
            raise ValueError("stub has no assets: default town name is missing")
        return int(main_map_name(player, default_map_name) != default_map_name)
    if kind == "payoutResource":
        from app.business.player_services import integer
        from app.business.production_inventory import RESOURCES

        if grade != "any" or level != "any" or target not in RESOURCES:
            raise ValueError("unsupported resource payment mission parameters")
        # PC :336-345 measures the CURRENT balance, not cumulative spending.
        return integer(player["resources"][RESOURCES[target]]["amount"])
    if kind == "storyQuestClear":
        from app.business.story_completion_facts import episode_complete

        # PoliticMissionConditionOne: any means quest0; target is parsed by PC
        # but is not used as an area/step selector. Completion is per episode.
        # Old saves may lack an episode fact despite ten committed area proofs.
        # The native completeFlags read uses this exact same pure predicate.
        return int(episode_complete(player, *_story_location(grade, level, target)))
    if (kind, grade, level, target) == ("errantryTimes", "any", "none", "none"):
        # PoliticMissionConditionOne.gafErrantryTimes:348-358; original missions
        # 144/147/148 require 1/3/5 completed journeys. Only receive3 increments.
        from app.business.player_services import integer
        return integer(player.get("counters", {}).get("errantryTimes", 0))
    if (kind, grade, level, target) == ("getKokudaka", "any", "any", "any"):
        from app.business.player_services import integer

        return integer(player.get("kokudaka"))
    if (kind, grade, level, target, code) == ("friendFirstClick", "any", "any", "any", FRIEND_TUTORIAL):
        return int(player.get("friendTutorialOpened") is True)
    if kind == "missionStatus":
        if target not in rows or level not in STATE_TO_LETTER:
            raise ValueError("unsupported mission status condition")
        current = state_of(player, rows, target)
        # Old saves predate server proofs. A finished self-acceptance tutorial has
        # necessarily passed accepted; this does not excuse any building condition.
        return int(current == level or (target == code and level == "accepted" and current == "finished"))
    if kind == "currentBuildingCount":
        from app.business.player_services import integer

        map_key = player["entity"].get("currentMapKey")
        if not map_key or map_key == "none":
            return 0
        minimum_level = -1 if level == "any" else int(level)
        # PC PoliticBuildingList.getBuildingCount filters the active map by
        # exact type and minimum level. Its grade argument is unused.
        return sum(
            1 for record in player["buildings"].values()
            if record.get("deployedMapKey") == map_key
            and record.get("buildingTypeId") == target
            and record.get("status") != "building"
            and (minimum_level == -1 or integer(record.get("level"), 1) >= minimum_level)
        )
    if kind not in ("totalBuildingCount", "categoryGradeCount"):
        if kind == "resourceCount" and grade == "any" and level == "any" and target in ("food", "gold", "wood", "iron"):
            from app.business.player_services import integer
            return integer(player["resources"][target]["amount"])
        raise ValueError(f"unsupported mission predicate: {kind}")
    minimum_grade = -1 if grade == "any" else int(grade)
    minimum_level = -1 if level == "any" else int(level)
    if kind == "categoryGradeCount" and player["entity"].get("currentMapKey") in (None, "", "none"):
        return 0
    count = 0
    for record in player["buildings"].values():
        if record.get("status") == "building":
            # StateBuilding.complete increments UserStatus's total counter before
            # queuing completeTasks. The mission finish can therefore arrive first.
            # Only totalBuildingCount shares that timing; category counts still
            # require IsBuildComplete. Require explicit server-owned readiness.
            remaining = record.get("remainedClickCount")
            if (kind != "totalBuildingCount"
                    or type(remaining) not in (int, float) or remaining != 0):
                continue
        type_id = record.get("buildingTypeId")
        if kind == "totalBuildingCount":
            # bundle: PoliticMissionConditionOne.gafGetTotalBuildingCount only
            # passes target to UserStatus.getBuildingCount; grade/level unused.
            count += int(type_id == target)
        elif (record.get("deployedMapKey") == player["entity"].get("currentMapKey")
              and (buildings.get(type_id) or {}).get("category") == target):
            from app.business.player_services import integer

            # bundle: PoliticBuildingList.cs:397-428. A higher grade counts
            # even below the requested level; level only breaks grade ties.
            actual_grade = integer(buildings[type_id].get("grade"), 1) if minimum_grade != -1 else -1
            if minimum_grade != -1 and actual_grade < minimum_grade:
                continue
            if (minimum_level != -1 and (minimum_grade == -1 or actual_grade == minimum_grade)
                    and integer(record.get("level"), 1) < minimum_level):
                continue
            count += 1
    return count


def completed(player: dict, rows: dict, buildings: dict, code: str, *, default_map_name=None) -> bool:
    row = rows[code]
    needed = int(row.get("needClearCount") or 0)
    if needed <= 0:
        raise ValueError("mission completion rules are missing")
    proofs = player.setdefault("missionChecks", {}).setdefault(code, [])
    clear = set(proofs)
    for group in range(1, 4):
        count = int(row.get(f"conditionCount{group}") or 0)
        # Old caches cannot prove an episode clear or a CURRENT payable balance.
        # Other predicates keep the PC's sticky, once-cleared behavior.
        if {"storyQuestClear", "payoutResource"}.intersection(row.get(f"conditionTypes{group}") or []):
            clear.discard(group)
        if count <= 0 or group in clear:
            continue
        columns = [row.get(f"{field}{group}") for field in
                   ("conditionTypes", "conditionGrades", "conditionLevels", "conditionTargets", "conditionCheckers", "conditionArgs")]
        if any(not isinstance(column, list) for column in columns) or len({len(column) for column in columns}) != 1:
            raise ValueError("mission condition columns are missing or inconsistent")
        passed = 0
        for kind, grade, level, target, checker, arg in zip(*columns):
            if checker not in ("eq_greater_than", "greater_than"):
                raise ValueError(f"unsupported mission comparator: {checker}")
            value = _measure(player, rows, buildings, kind, grade, level, target, code,
                             default_map_name=default_map_name)
            passed += int(value >= int(arg) if checker == "eq_greater_than" else value > int(arg))
        if passed >= count:
            clear.add(group)
    player["missionChecks"][code] = sorted(clear)
    return len(clear) >= needed


def _pay_resources(player: dict, row: dict, groups: list[int]) -> None:
    """Debit qualifying payment groups once, with the closing state transaction.

    Only the original single-resource group structure is supported. New table
    structures need evidence rather than silently selecting arbitrary costs.
    """
    from app.business.player_services import integer
    from app.business.production_inventory import RESOURCES

    costs = {}
    selected = sorted(groups)[:int(row["needClearCount"])]
    if any("payoutResource" in (row.get(f"conditionTypes{group}") or [])
           for group in set(groups) - set(selected)):
        raise ValueError("unsupported resource payment group selection")
    for group in selected:
        kinds = row.get(f"conditionTypes{group}") or []
        if "payoutResource" not in kinds:
            continue
        if kinds != ["payoutResource"] or row.get(f"conditionCount{group}") != 1:
            raise ValueError("unsupported resource payment condition group")
        item = row[f"conditionTargets{group}"][0]
        key = RESOURCES[item]
        costs[key] = integer(costs.get(key, 0) + integer(row[f"conditionArgs{group}"][0], 1))
    for key, amount in costs.items():
        if integer(player["resources"][key]["amount"]) < amount:
            raise ValueError("insufficient resources for mission payment")
    for key, amount in costs.items():
        player["resources"][key]["amount"] -= amount


def transition(player: dict, rows: dict, buildings: dict, code: str, target: str, *, level_limit=None,
               default_map_name=None) -> str:
    if code == SYSTEM_MISSION or code not in rows or target not in STATE_TO_LETTER:
        raise ValueError("unknown mission or invalid state")
    previous = state_of(player, rows, code)
    if previous == target:
        return previous
    order = list(STATE_TO_LETTER)
    if target == "locked" or order.index(target) < order.index(previous):
        raise ValueError("mission state cannot move backwards")
    if not eligible(player, rows, code, level_limit=level_limit):
        raise ValueError("mission prerequisites are not satisfied or not implemented")
    if target in ("finished", "closed"):
        # PoliticMissionProgressStatus.phaseOpened (PC:305-343) goes directly to
        # finished when conditions were met before acceptance. No accepted RPC
        # is sent in that branch. Still require the same server-owned proofs;
        # this does not permit locked -> finished or opened -> closed.
        allowed_previous = (previous in ("accepted", "finished")
                            or previous == "opened" and target == "finished")
        if not allowed_previous or not completed(player, rows, buildings, code, default_map_name=default_map_name):
            raise ValueError("mission completion conditions are not satisfied")
        if target == "closed":
            _pay_resources(player, rows[code], player["missionChecks"][code])
        # Persist old-save recovery only with a legal transition. A failed batch,
        # reward or CAS commit rolls this fact back with the mission state.
        from app.business.story_completion_facts import record_ordinary_episode

        row, now = rows[code], int(time())
        for group in player["missionChecks"][code]:
            for kind, grade, level, condition_target in zip(*(row.get(f"{field}{group}") or [] for field in
                    ("conditionTypes", "conditionGrades", "conditionLevels", "conditionTargets"))):
                if kind == "storyQuestClear":
                    record_ordinary_episode(player, *_story_location(grade, level, condition_target), now)
    player["missions"][str(rows[code]["index"])] = STATE_TO_LETTER[target]
    if target == "accepted":
        # A verified condition stays cleared, like PoliticMissionConditionOne.clearTime_.
        # Unsupported later missions may be accepted, but cannot be falsely completed.
        try:
            completed(player, rows, buildings, code, default_map_name=default_map_name)
        except (ValueError, TypeError):
            pass
    return previous
