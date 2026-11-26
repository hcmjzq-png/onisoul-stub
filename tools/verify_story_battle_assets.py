"""Read-only story battle asset audit. No server, database or client is started.

No arguments validates the checked-in evidence snapshot (not the installed game).
--assets rechecks actual bytes and fails closed on missing/transparent resources.
--capture creates a new snapshot; --out must be an absent explicit file.
UnityPy/Pillow are lazy, optional analysis dependencies, never server dependencies.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DEFAULT_CONFIG = ROOT / "config/story-battle-visuals-audit.json"
VOICE_SCENES = {"1": "BeforeBattle", "2": "SkillAndCombo", "3": "VsWon",
                "4": "VsLost", "5": "Attack", "6": "Damage"}
CORE_TIMELINES = ("Intro_0001", "Intro_0001_Chara_L", "Intro_0001_Chara_R", "Intro_0001_Back",
    "Skill_After_A_Start", "Skill_After_D_Start", "Round_VS", "Round_VS_Chara_L", "Round_VS_Chara_R",
    "Round_Result_Win_A0001", "Round_Critical_A0001", "Round_OverKill_Start", "Round_OverKill_End",
    "effect_99_N_0001", "effect_99_N_0011", "effect_99_N_0012", "effect_99_R_0021", "effect_99_R_0022")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_relative(value: str) -> Path:
    p = PurePosixPath(value)
    if (not value or p.is_absolute() or ".." in p.parts or ":" in value
            or "\\" in value or any(x in value for x in ("\0", "\n", "\r"))):
        raise ValueError("unsafe relative resource path")
    return Path(*p.parts)


def under(root: Path, relative: str) -> Path:
    result = (root / safe_relative(relative)).resolve()
    if not result.is_relative_to(root.resolve()):
        raise ValueError("resource escapes source root")
    return result


def bundle_key(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
        raise ValueError("invalid logical bundle name")
    return hashlib.md5(name.encode("utf-16le")).hexdigest() + ".unity3d"


def image_proof(image: Any) -> dict:
    from tools.story_s23_assets import inspect_image
    return inspect_image(image)


def inspect_bundle(blob: bytes, requests: list[dict]) -> dict:
    import UnityPy
    env = UnityPy.load(blob)
    containers = {k.lower(): o for k, o in env.container.items()}
    counts = Counter(o.type.name for o in env.objects)
    result = {"sha256": sha(blob), "bytes": len(blob), "classes": dict(counts),
              "container_count": len(containers), "objects": {}, "issues": []}
    for req in requests:
        name, kind = req["name"], req["type"]
        obj = containers.get(name.lower())
        proof: dict[str, Any] = {"type": kind, "container_hit": obj is not None}
        if obj is None or obj.type.name != kind:
            result["issues"].append("object_missing:" + name)
        elif kind == "Texture2D":
            texture = obj.read()
            proof.update(image_proof(texture.image))
            proof["object_name"] = texture.m_Name
            if not proof["real_image"]:
                result["issues"].append("transparent_or_flat:" + name)
        elif kind == "AudioClip":
            tree = obj.read_typetree()
            # Raw PCM length is not a proof of audible sound. Decode separately
            # when reviewing audio; embedded data must at least be nonempty.
            data = tree.get("m_AudioData", tree.get("m_Resource", {}))
            proof["payload_bytes"] = len(data) if isinstance(data, (bytes, list)) else 0
            proof["audibility"] = "待验证"
            if not proof["payload_bytes"]:
                result["issues"].append("audio_payload_unverified:" + name)
        result["objects"][name] = proof
    return result


def request_asset(assets: dict, kind: str, bundle: str, name: str,
                  typ: str, role: str) -> str:
    key = kind + "/" + bundle
    row = assets.setdefault(key, {"kind": kind, "bundle": bundle,
        "path": "bundles/" + kind + "/" + bundle_key(bundle),
        "source_status": "bundle", "requests": [], "roles": []})
    req = {"name": name, "type": typ}
    if name and req not in row["requests"]:
        row["requests"].append(req)
    if role not in row["roles"]:
        row["roles"].append(role)
    return key


def make_manifest(assets_root: Path, code_root: Path | None = None) -> dict:
    from app.minijson import parse_json_document
    proofs: dict = {}

    def table(name: str) -> dict:
        raw = under(assets_root, "tables/" + name + ".json").read_bytes()
        proofs[name] = {"source_status": "bundle", "sha256": sha(raw)}
        return parse_json_document(raw)[name]

    assets: dict = {}
    monsters, scopes, musics = {}, {}, set()
    definitions = table("monster_story_1")
    for name in ("quest_1_0000", "quest_1_0001"):
        for sid, row in table(name).items():
            if name.endswith("0001") and row["chapterNo"] not in range(1, 6):
                continue
            events = [row.get(f"event{i}", []) for i in range(1, 11)]
            ids = sorted({e[3] for e in events if len(e) >= 4 and e[1] in (6, 7)})
            bg = row["bgImage"]
            scope = name + "/" + sid
            bg_key = request_asset(assets, "qbg", bg, bg, "Texture2D", "battle_background")
            scopes[scope] = {"background": bg_key, "monsters": ids,
                             "bgm": row["bgm"], "source_status": "bundle"}
            musics.add(row["bgm"])
            for ident in ids:
                source = definitions[ident]
                portrait = source["images"] + "_01_3_01"
                asset = request_asset(assets, "cch", portrait, portrait, "Texture2D", "monster")
                monster = monsters.setdefault(ident, {"images": source["images"],
                    "voice": source["voice"], "asset": asset, "scopes": [], "source_status": "bundle"})
                monster["scopes"].append(scope)
    voices = table("characterVoice")
    voice_users: dict[str, list[str]] = {}
    for ident, monster in monsters.items():
        voice_users.setdefault(monster["voice"], []).append(ident)

    # Cover every possible five-card starter formation, all 47 countries. A
    # later owned/upgraded card is an explicit additional --formation input.
    characters, items = table("character"), table("item01")
    players = {}
    for country, row in table("beginning_equipment").items():
        for field in ("questCharacters", "attackCharacters", "defenseCharacters"):
            for item in row[field]:
                ident = items[item]["parameterId"]
                ch = characters[ident]
                base = ch["images"] + "_01"
                asset = request_asset(assets, "chara", base, base + "_3_01", "Texture2D", "player")
                for suffix in ("_1_03", "_1_02"):
                    request_asset(assets, "chara", base, base + suffix, "Texture2D", "player_card")
                players.setdefault(ident, {"asset": asset, "voice": ch["voice"],
                    "troopClass": ch["troopClass"], "source_status": "bundle"})
                voice_users.setdefault(ch["voice"], []).append(ident)
    voice_rows = {}
    for voice, users in sorted(voice_users.items()):
        source = voices.get(voice, {})
        row = voice_rows[voice] = {"users": sorted(set(users)), "scenes": {}}
        for scene, label in VOICE_SCENES.items():
            files = source.get(scene)
            row["scenes"][label] = files
            for filename in files or []:
                request_asset(assets, "vse", filename, filename, "AudioClip", "voice_" + label)
    music_rows = table("music")
    music = {}
    for ident in sorted(musics | {"music_battle", "music_boss", "music_versus"}):
        if ident in ("", "none"):
            continue
        filename = music_rows[ident]["fileName"]
        key = request_asset(assets, "bgm", filename, filename, "AudioClip", "bgm")
        music[ident] = {"fileName": filename, "asset": key,
                        "legacy_ogg_path": "bundles/bgm/" + filename + ".ogg", "source_status": "bundle"}
    for row in table("soundEffect").values():
        request_asset(assets, "se", row["bundleName"], row["fileName"], "AudioClip", "se")
    for name in ("vsBattle", "vsBattleAssets", "globalAssets", "vsBattleReturn"):
        request_asset(assets, "scene", name, "", "", "battle_scene")
    for name in CORE_TIMELINES:
        request_asset(assets, "scene", "vsBattleAssets", name, "GameObject", "battle_timeline")

    # All battle-compatible plates are audited, not just today's equipped skills.
    skills = {}
    for tab, kind, prefix in (("skill", "skillplate", "skill"),
                               ("monsterSkill", "mskillplate", "mskill"),
                               ("equipSkill", "eskillplate", "eskill")):
        for ident, row in table(tab).items():
            image = row.get("images")
            if not image or image == "none" or row.get("type") not in (None, "battle"):
                continue
            key = request_asset(assets, kind, image.lower(), image + "_L", "Texture2D", prefix)
            if prefix != "mskill":
                request_asset(assets, kind, image.lower(), image + "_S", "Texture2D", prefix)
            skills[ident] = {"asset": key, "effectCategory": row.get("effectCategory"),
                             "source_status": "bundle"}
    code = {}
    if code_root:
        for path in sorted(code_root.glob("Battle*.cs")):
            code[path.name] = {"sha256": sha(path.read_bytes()), "source_status": "bundle"}
    return {"schema_version": 1, "captured": "2026-11-26", "runtime_integrated": False,
        "client_verified": False, "source_status": "bundle", "table_proofs": proofs,
        "client_code_proofs": code, "scopes": scopes, "monsters": monsters, "players": players,
        "voice_rows": voice_rows, "music": music, "skills": skills, "assets": assets,
        "limitations": ["Offline audit is not HTTP/client acceptance.",
            "Owned/upgraded cards outside the starter roster require an extended manifest.",
            "Audio payload existence does not prove audibility.",
            "Scene dependency graph and shader/runtime timing remain client acceptance gates."],
        "rollback": "Do not mount the review output; remove its directory to discard it."}


def resolve_candidates(root: Path, row: dict, overlays: list[str]) -> list[Path]:
    relative = row["path"].removeprefix("bundles/")
    return [under(root, overlay + "/" + relative) for overlay in overlays] + [under(root, row["path"])]


def audit_scene_graph(root: Path) -> dict:
    """Match actual serialized cabinet identities, not external filename guesses."""
    import UnityPy
    from tools.port_building_bundle import read_tree
    registry, loaded, failures = {}, {}, []
    for path in sorted((root / "bundles/scene").glob("*.unity3d")):
        try:
            env = UnityPy.load(path.read_bytes())
            loaded[path.name] = env
            for obj in env.objects:
                registry[obj.assets_file.name.lower()] = path.relative_to(root).as_posix()
        except Exception:
            failures.append(path.name)
    results = {}
    for logical in ("vsBattle", "vsBattleAssets", "globalAssets", "vsBattleReturn"):
        env = loaded.get(bundle_key(logical))
        if env is None:
            results[logical] = {"issues": ["scene_unreadable"]}
            continue
        archives = {x.path for obj in env.objects for x in obj.assets_file.externals}
        missing = sorted(x for x in archives if not x.startswith("library/") and x.lower() not in registry)
        timelines, errors, se_ids = [], 0, set()
        for obj in env.objects:
            if obj.type.name != "MonoBehaviour":
                continue
            try:
                tree = read_tree(obj)[0]
                if "tracks" in tree and "innerTimelines" in tree:
                    go = obj.assets_file.objects.get(tree["m_GameObject"]["m_PathID"])
                    if go:
                        timelines.append(read_tree(go)[0]["m_Name"])
                for entry in tree.get("seData", []):
                    if entry.get("id"):
                        se_ids.add(entry["id"])
            except Exception:
                errors += 1
        issues = (["unresolved_archive:" + x for x in missing]
                  + (["managed_layout_unverified"] if errors else []))
        if logical == "vsBattleAssets":
            issues += ["timeline_component_missing:" + x for x in CORE_TIMELINES if x not in timelines]
        results[logical] = {"issues": issues, "timeline_count": len(timelines),
            "se_ids": sorted(se_ids), "managed_errors": errors, "unresolved_archives": missing}
    return {"scenes": results, "unreadable_scene_files": failures,
            "zero_missing_effects": all(not r["issues"] for r in results.values()),
            "runtime_shader_and_timing_verified": False}


def audit(manifest: dict, root: Path, overlays: list[str] | None = None) -> dict:
    import UnityPy  # fail explicitly when real inspection dependencies are absent
    from PIL import Image  # noqa: F401
    overlays = overlays or []
    result, cache = {}, {}
    for key, row in manifest["assets"].items():
        candidates = resolve_candidates(root, row, overlays)
        existing = [p for p in candidates if p.is_file()]
        if not existing:
            result[key] = {"status": "missing", "issues": ["bundle_missing"], "candidates": []}
            continue
        path = existing[0]
        blob = path.read_bytes()
        try:
            digest = sha(blob)
            cache_key = (digest, json.dumps(row["requests"], sort_keys=True))
            if cache_key not in cache:
                cache[cache_key] = inspect_bundle(blob, row["requests"])
            proof = cache[cache_key]
            result[key] = {"status": "invalid" if proof["issues"] else "present",
                "path": path.relative_to(root).as_posix(), **proof,
                "candidates": [p.relative_to(root).as_posix() for p in existing]}
        except Exception as exc:
            # Never dump library errors containing private local filesystem paths.
            result[key] = {"status": "unverified", "issues": ["decode_error:" + type(exc).__name__],
                           "path": path.relative_to(root).as_posix(), "sha256": sha(blob)}
    music = {}
    for ident, row in manifest["music"].items():
        entry = result[row["asset"]]
        music[ident] = {"status": entry["status"], "asset": row["asset"],
                        "audibility": "待验证"}
    stats = dict(Counter(row["status"] for row in result.values()))
    scenes = audit_scene_graph(root) if any(r.get("kind") == "scene" for r in manifest["assets"].values()) else None
    return {"assets": result, "music": music, "statistics": stats, "scene_graph": scenes,
            "overlays": overlays, "zero_missing": all(r["status"] == "present" for r in result.values()),
            "zero_missing_music": all(r["status"] == "present" for r in music.values()),
            "client_verified": False}


def validate_manifest(doc: dict) -> dict:
    if doc.get("schema_version") != 1 or doc.get("runtime_integrated") is not False:
        raise ValueError("audit-only schema required")
    if doc.get("client_verified") is not False:
        raise ValueError("offline snapshot must not claim client acceptance")
    scopes = doc["scopes"]
    expected = {f"quest_1_0001/{e}_{c}_{s}" for e in range(1, 6)
                for c in range(1, 11) for s in range(1, 16)}
    expected |= {f"quest_1_0000/1_1_{s}" for s in range(1, 11)}
    if set(scopes) != expected:
        raise ValueError("scope must cover 750 patrol sections and 10 tutorial cells")
    for row in doc["assets"].values():
        if not re.fullmatch(r"[A-Za-z0-9_-]+", row["kind"]):
            raise ValueError("invalid resource kind")
        if row["path"] != "bundles/" + row["kind"] + "/" + bundle_key(row["bundle"]):
            raise ValueError("UTF-16LE MD5 path mismatch")
        safe_relative(row["path"])
        if row["source_status"] != "bundle":
            raise ValueError("request source must be explicit")
        plan = row.get("remediation")
        if plan:
            if plan["classification"] not in {"original_asset", "repacked_original", "visual_fallback"}:
                raise ValueError("invalid remediation classification")
            safe_relative(plan["path"])
            if plan["root"] not in {"assets", "art", "library"} or plan["format"] not in {"image", "bundle", "bundle_copy"}:
                raise ValueError("invalid remediation source")
            if not re.fullmatch(r"[0-9a-f]{64}", plan["sha256"]):
                raise ValueError("invalid source fingerprint")
            if plan["format"] != "bundle_copy" and not re.fullmatch(r"[0-9a-f]{64}", plan["pixel_sha256"]):
                raise ValueError("invalid pixel fingerprint")
            if plan["classification"] == "visual_fallback" and not plan.get("label"):
                raise ValueError("fallback must be labelled")
    for row in scopes.values():
        if row["background"] not in doc["assets"] or any(m not in doc["monsters"] for m in row["monsters"]):
            raise ValueError("broken scope asset reference")
    observed = doc.get("observed")
    if observed:
        if set(observed["assets"]) != set(doc["assets"]):
            raise ValueError("observed asset coverage mismatch")
        actual = dict(Counter(r["status"] for r in observed["assets"].values()))
        if actual != observed["statistics"]:
            raise ValueError("snapshot statistics mismatch")
        if observed["zero_missing"] != all(r["status"] == "present" for r in observed["assets"].values()):
            raise ValueError("false zero-missing claim")
        for key, row in observed["assets"].items():
            if row["status"] == "present" and row.get("issues"):
                raise ValueError("asset with issues cannot be present: " + key)
    return {"sections": len(scopes), "monsters": len(doc["monsters"]),
            "players": len(doc["players"]), "bundles": len(doc["assets"]),
            "snapshot_only": True, "client_verified": False}


def write_new_json(path: Path, data: dict) -> None:
    # Create-only, no implicit mkdir or overwrite; outputs are explicit.
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def check_report_output(path: Path, sources: list[Path]) -> None:
    resolved = path.resolve()
    for source in sources:
        source = source.resolve()
        if resolved.is_relative_to(source):
            raise ValueError("audit output cannot be inside a read-only source")
        if source.name.lower() == "pc" and source.parent.name.lower() == "assets":
            if resolved.is_relative_to(source.parent.parent):
                raise ValueError("audit output cannot be inside the runtime installation")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--assets", type=Path)
    parser.add_argument("--overlay", action="append", default=[], help="explicit asset-root-relative precedence, repeat highest first")
    parser.add_argument("--client-code", type=Path)
    parser.add_argument("--capture", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.out:
            check_report_output(args.out, [p for p in (args.assets, args.client_code) if p])
        if args.capture:
            if not args.assets or not args.out:
                parser.error("--capture requires --assets and --out")
            doc = make_manifest(args.assets, args.client_code)
            doc["observed"] = audit(doc, args.assets, args.overlay)
            validate_manifest(doc)
            write_new_json(args.out, doc)
            print(json.dumps(doc["observed"]["statistics"]))
            return 0  # capturing known failures is not asset acceptance
        doc = json.loads(args.config.read_text(encoding="utf-8"))
        result = validate_manifest(doc)
        if args.assets:
            result = audit(doc, args.assets, args.overlay)
        if args.out:
            write_new_json(args.out, result)
        print(json.dumps(result.get("statistics", result), ensure_ascii=False))
        return int(bool(args.assets) and not (result["zero_missing"] and result["zero_missing_music"]
            and (result.get("scene_graph") or {}).get("zero_missing_effects", False)))
    except (ValueError, OSError, ImportError) as exc:
        print("audit failed: " + type(exc).__name__, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
