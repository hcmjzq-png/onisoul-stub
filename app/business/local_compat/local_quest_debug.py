"""Native quest debug routes for the installed local patrol preview."""
from __future__ import annotations

from functools import partial
from pathlib import Path

from app import environment, paths, state
from app.business import response_shapes
from app.business.player_services import PlayerServices, integer

SET_QUEST_STEP = "debug/setQuestStep"
QUEST_FLAGS = "debug/debugGetQuestCompleteFlags"
QUEST_OPEN = "debug/debugOpenQuest"
FORCE_PROGRESS = "debug/forceProgressQuest"
NORMAL_FLAGS = "quest/getQuestCompleteFlags"
NORMAL_OPEN = "quest/openQuest"
NORMAL_CHAPTER = "quest/getChapterData"
PATROL_STATE = "patrolStoryV1"
DEBUG_FRONT = "localQuestDebugFrontV1"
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


def force_progress(gameplay, params: dict, session: dict | None) -> dict:
    player_id = gameplay._player_id(session)
    if not enabled() or not player_id:
        return gameplay._failure(FORCE_PROGRESS, "需要登录已启用巡检的本地测试服。")
    try:
        if params.get("questType") != "story" or integer(params.get("questId"), 1, 1) != 1:
            raise ValueError("当前调试只支持领内巡检篇。")
        chapter = integer(params.get("chapter"), 1, 2)
        area = integer(params.get("area"), 1, 10)
        with state.atomic(player_ids=(player_id,)) as unit:
            player = unit.players[player_id]
            if not player.get("entity", {}).get("created"):
                raise ValueError("请先创建本地角色。")
            player[DEBUG_FRONT] = {"chapter": chapter, "area": area}
    except ValueError as exc:
        return gameplay._failure(FORCE_PROGRESS, str(exc))
    return response_shapes.success(FORCE_PROGRESS)


def revoke_front(player_id: str) -> None:
    if not enabled() or not player_id:
        raise ValueError("请先选择本地巡检角色。")
    with state.atomic(player_ids=(player_id,)) as unit:
        unit.players[player_id].pop(DEBUG_FRONT, None)


def project_front(api: str, params: dict, body: dict, player: dict) -> dict:
    # Front flags belong to the retired free patrol preview. Never overlay the
    # twenty trusted areas, including accounts with no new ledger yet.
    if api == NORMAL_FLAGS or (api == NORMAL_CHAPTER and params.get("questId") == 1
                              and params.get("chapterId") in (1, 2)):
        return body
    front = player.get(DEBUG_FRONT)
    if not front:
        return body
    chapter, area = front["chapter"], front["area"]
    if api == NORMAL_FLAGS:
        flags = body.get("quest_1_0001")
        if flags is not None:
            earlier = {f"chapter{number}": 1.0 for number in range(1, chapter)}
            return {**body, "quest_1_0001": {**flags, **earlier}}
    if api == NORMAL_CHAPTER and params.get("questId") == 1 and params.get("chapterId") == chapter:
        marks = {key: {**body[key], "complete": 1.0}
                 for number in range(1, area) if (key := f"area{number}") in body}
        return {**body, **marks}
    return body


def read_with_front(api, body, params, session) -> dict:
    player_id = (session or {}).get("playerId")
    if (not player_id or params.get("questType") != "story"
            or body.get("succeeded") is False or body.get("errorReason")):
        return body
    return project_front(api, params, body, state.load(player_id))


def register(registry, gameplay) -> None:
    if not enabled():
        return
    debug = PlayerServices(gameplay)
    handler = partial(debug.call, SET_QUEST_STEP, advance_patrol_step)
    registry.register(SET_QUEST_STEP, gameplay._guard(SET_QUEST_STEP, handler))
    registry.register(FORCE_PROGRESS, gameplay._guard(FORCE_PROGRESS, partial(force_progress, gameplay)))

    read_chapter = registry._handlers.get(NORMAL_CHAPTER)
    if read_chapter is not None:
        def chapter_with_front(params, session):
            return read_with_front(NORMAL_CHAPTER, read_chapter(params, session), params, session)

        registry.register(NORMAL_CHAPTER, chapter_with_front)

    for api, normal in ((QUEST_FLAGS, NORMAL_FLAGS), (QUEST_OPEN, NORMAL_OPEN)):
        available = normal in registry.known()
        registry.register(api, partial(forward, registry, gameplay, api, normal, available))


def forward(registry, gameplay, api, normal, available, params, session) -> dict:
    if not available:
        return gameplay._failure(api, "本机未接入对应的正常物语接口。")
    body = registry.dispatch(normal, params, session)[1]
    # City mission checks keep using the normal flags to validate real progress.
    return read_with_front(normal, body, params, session) if api == QUEST_FLAGS else body
