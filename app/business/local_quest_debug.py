"""Native quest debug routes for the installed local patrol preview."""
from __future__ import annotations

from functools import partial
from pathlib import Path

from app import environment, paths
from app.business.player_services import PlayerServices, integer

SET_QUEST_STEP = "debug/setQuestStep"
QUEST_FLAGS = "debug/debugGetQuestCompleteFlags"
QUEST_OPEN = "debug/debugOpenQuest"
NORMAL_FLAGS = "quest/getQuestCompleteFlags"
NORMAL_OPEN = "quest/openQuest"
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

    for api, normal in ((QUEST_FLAGS, NORMAL_FLAGS), (QUEST_OPEN, NORMAL_OPEN)):
        available = normal in registry.known()
        registry.register(api, partial(forward, registry, gameplay, api, normal, available))


def forward(registry, gameplay, api, normal, available, params, session) -> dict:
    if not available:
        return gameplay._failure(api, "本机未接入对应的正常物语接口。")
    return registry.dispatch(normal, params, session)[1]
