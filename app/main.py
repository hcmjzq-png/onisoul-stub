"""服务入口：组装配置、注册表与 HTTP 服务。

用法：
    python -m app.main                 # 读环境变量
    python -m app.main --host 0.0.0.0 --port 18080
    python -m app.main --init-schema   # 启动前导入 db/schema.sql
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

from app import config, db, state, environment
from app.business.gameplay import GameplayService
from app.business.storage_expansion import StorageExpansion
from app.business.local_compat.local_character_debug import register as register_local_character_debug
from app.business.local_compat.local_equip_debug import register as register_local_equip_debug
from app.business.local_compat.local_inventory_debug import register as register_local_inventory_debug
from app.business.local_compat.local_lottery import register as register_local_lottery
from app.business.local_compat.local_player_tools import register as register_local_player_tools
from app.business.local_compat.local_production_debug import register as register_local_production_debug
from app.business.local_compat.local_quest_menu import register_closed_mode_open_quest
from app.business.local_compat.local_raid_debug import register as register_local_raid_debug
from app.business.local_compat.local_siege import register as register_local_siege
from app.business.local_compat.local_state_debug import register as register_local_state_debug
from app.business.local_compat.local_turf_campaign import register as register_local_turf_campaign
from app.business.social_services import SocialServices
from app.business.social_inbox_services import SocialInboxServices
from app.business.invitations import Invitations
from app.business.eventcodes import Eventcodes
from app.business.mailbox import Mailbox
from app.business.friend_production import FriendProduction
from app.business.periodic import register as register_periodic
from app.business.turf_war import register as register_turf_war
from app.business.registry import Registry
from app.business.raid_battles import RaidBattles
from app.business.normal_vs import NormalVs
from app.business.resource_auction import ResourceAuction
from app.business.gigantic_raids import GiganticRaids
from app.business.story_quest import StoryQuest
from app.business.story_tutorial import StoryTutorial
from app.business.random_quest import RandomQuestService
from app.business.local_compat.local_quest_debug import register as register_local_quest_debug
from app.transport import http_server
from app.transport.local_library_assets import LibraryOverlay
from app.transport.static import StaticFiles


def build_registry(*, library_overlay: LibraryOverlay | None = None) -> Registry:
    """注册业务接口：先按契约表登记 402 个端点的占位响应，真实实现在此之前登记。

    占位响应的意义是让客户端「不撞 404、能继续走下一批请求」；业务语义仍为空。
    """
    registry = Registry()
    gameplay = GameplayService()
    gameplay.register(registry)
    StorageExpansion(gameplay).register(registry, compat=True)
    RaidBattles(gameplay).register(registry)
    NormalVs(gameplay).register(registry)
    ResourceAuction(gameplay).register(registry)
    GiganticRaids(gameplay).register(registry)
    social = SocialServices(gameplay, atomic_players=state.atomic_players)
    social.register(registry)
    FriendProduction(gameplay, social).register(registry)
    SocialInboxServices(gameplay).register(registry)
    Invitations(gameplay).register(registry)
    Eventcodes(gameplay).register(registry)
    mailbox = Mailbox(gameplay)
    mailbox.register(registry)
    register_turf_war(registry)
    register_periodic(registry, notification_provider=social.notifications,
                      mail_provider=mailbox.notifications)
    # The retired free patrol preview must not remain a fallback writer for the
    # twenty real areas or accept its old numeric encounter IDs.
    StoryQuest(gameplay).register(registry)
    StoryTutorial(gameplay).register(registry)
    register_closed_mode_open_quest(registry, gameplay)
    RandomQuestService(gameplay).register(registry)
    register_local_quest_debug(registry, gameplay)
    register_local_lottery(registry, gameplay)
    register_local_inventory_debug(registry, gameplay)
    register_local_equip_debug(registry, gameplay)
    register_local_character_debug(registry, gameplay)
    register_local_production_debug(registry, gameplay)
    register_local_raid_debug(registry, gameplay)
    register_local_state_debug(registry, gameplay, social)
    register_local_player_tools(registry, gameplay, social)
    register_local_turf_campaign(registry, gameplay)
    register_local_siege(registry, gameplay)
    registry.register_contract_defaults()
    if library_overlay is not None:
        library_overlay.register_revisions(registry)
    return registry


def _startup_source_version(source: str, related_sources: tuple[str | None, ...]) -> tuple[str, str]:
    """Describe the checkout containing the running modules, independent of the profile."""
    try:
        entry = Path(source).resolve(strict=True)
        root = entry.parents[1]
        if any(path is None for path in related_sources):
            return "unknown", "source-unavailable"
        files = [entry, *(Path(path).resolve(strict=True) for path in related_sources if path)]
        if any(not path.is_relative_to(root) for path in files):
            return "unknown", "mixed-source"
        git_env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}

        def git(*args: str) -> str:
            return subprocess.run(
                ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(root), *args],
                capture_output=True, text=True, check=True, timeout=2, env=git_env,
            ).stdout.strip()

        top, sha = git("rev-parse", "--show-toplevel", "HEAD").splitlines()
        if Path(top).resolve() != root or not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", sha):
            return "unknown", "git-unavailable"
        git("ls-files", "--error-unmatch", "--", *(path.relative_to(root).as_posix() for path in files))
        dirty = bool(git("status", "--porcelain"))
        if git("rev-parse", "HEAD") != sha:
            return "unknown", "checkout-changed"
        return sha, "dirty" if dirty else "clean"
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return "unknown", "git-unavailable"


def main(argv: list[str] | None = None, *, library_overlay: LibraryOverlay | None = None,
         local_patrol_assets: bool = False) -> int:
    parser = argparse.ArgumentParser(description="OniSoul Stub server")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--init-schema", action="store_true", help="启动前导入建表 SQL")
    args = parser.parse_args(argv)

    cfg = config.load_config()
    identity = environment.identity()  # Refuse an incomplete/mislabelled operator profile.
    if library_overlay is not None or local_patrol_assets:
        from app.transport.local_library_assets import require_local
        require_local()
    host = args.host or cfg.host
    port = args.port or cfg.port

    if args.init_schema:
        db.init_schema()

    static_files = None
    if library_overlay is not None or local_patrol_assets:
        static_files = StaticFiles(library_overlay=library_overlay, local_patrol_assets=local_patrol_assets)
    registry = build_registry(library_overlay=library_overlay)
    httpd = http_server.serve(host, port, registry, static_files=static_files)
    source_files = [http_server.__file__]
    if library_overlay is not None:
        source_files.append(getattr(sys.modules.get(type(library_overlay).__module__), "__file__", None))
    if library_overlay is not None or local_patrol_assets:
        source_files.append(getattr(sys.modules.get("__main__"), "__file__", None))
    source_sha, source_state = _startup_source_version(__file__, tuple(source_files))
    print(
        f"[stub] 监听 {host}:{port} source_git_sha={source_sha} source_git_state={source_state} "
        f"profile_build_id={identity.get('build_id', 'unset')!r}",
        flush=True,
    )
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[stub] 退出")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
