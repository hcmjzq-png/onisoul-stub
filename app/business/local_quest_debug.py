"""Original Debug Step action for the installed local patrol preview."""
from __future__ import annotations

from functools import partial
from pathlib import Path

from app import environment, paths
from app.business.player_services import PlayerServices, integer

SET_QUEST_STEP = "debug/setQuestStep"
QUEST_FLAGS = "debug/debugGetQuestCompleteFlags"
NORMAL_FLAGS = "quest/getQuestCompleteFlags"
PATROL_STATE = "patrolStoryV1"
# The installed patrol preview triggers a normal encounter on step 15.
BEFORE_ENCOUNTER = 14


def enabled() -> bool:
    return (environment.identity().get("environment") == "local-test"
            and (Path(paths.PC_BUNDLE_DIR).parent / "patrol-first-two" / "active.json").is_file())


def advance_patrol_step(player: dict, params: dict) -> dict:
    if params.get("questType") != "story":
        raise ValueError("Debug Step requires the local patrol story")
    quest = integer(params.get("questId"), 1, 1)
    chapter = integer(params.get("chapterId"), 1, 2)
    area = integer(params.get("areaId"), 1, 10)
    target = min(integer(params.get("step")), BEFORE_ENCOUNTER)
    patrol = player.get(PATROL_STATE, {})
    saved = patrol.get("areas", {}).get(f"{chapter}_{area}")
    if saved is None:
        raise ValueError("Open the patrol chapter before using Debug Step")

    current = integer(saved.get("step"), 0, BEFORE_ENCOUNTER + 1)
    if not saved.get("complete") and not saved.get("battle") and target > current:
        current = target
        saved["step"] = current
        patrol["current"] = {"quest": quest, "chapter": chapter, "area": area, "step": current}
    return {"step": float(current)}


def register(registry, gameplay) -> None:
    if not enabled():
        return
    debug = PlayerServices(gameplay)
    handler = partial(debug.call, SET_QUEST_STEP, advance_patrol_step)
    registry.register(SET_QUEST_STEP, gameplay._guard(SET_QUEST_STEP, handler))

    has_flags = NORMAL_FLAGS in registry.known()

    def flags(params, session):
        if not has_flags:
            return gameplay._failure(QUEST_FLAGS, "本机物语完成标记尚未接入。")
        return registry.dispatch(NORMAL_FLAGS, params, session)[1]

    registry.register(QUEST_FLAGS, flags)
