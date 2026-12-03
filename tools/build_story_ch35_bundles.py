"""Build the 30 author-completed patrol bundles in a new offline directory."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.build_patrol_story import bundle, compile_chapter, key
from tools.verify_story_combo import require, zero_mp_trace

SOURCE = ROOT / "config/story-patrol-ch3-5-dialogue.json"
CHAPTERS = tuple((episode, area) for episode in range(3, 6) for area in range(1, 11))
PHASES = ("opening", "progression", "before_battle", "battle", "after_battle", "ending")


def digest(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def write_json(path: Path, data: dict) -> None:
    path.write_bytes((json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8"))


def script_name(episode: int, area: int) -> str:
    return f"stq1_patrol{episode:02}{area:02}_01"


def bundle_file(name: str) -> str:
    return key(name.rsplit("_", 1)[0])


def read_bundle(blob: bytes, name: str) -> tuple[str, str]:
    import UnityPy

    names = (name, name + "_stringtable.json")
    env = UnityPy.load(blob)
    require(set(env.container) == set(names), f"{name}: container keys differ")
    types = Counter(obj.type.name for obj in env.objects)
    require(types == {"TextAsset": 2, "AssetBundle": 1}, f"{name}: expected two TextAssets")
    require(all(int(obj.platform) == 7 for obj in env.objects), f"{name}: expected PC platform 7")
    text = []
    for entry in names:
        pointer = env.container[entry]
        asset = pointer.read()
        require(asset.m_Name == entry, f"{entry}: internal name differs")
        text.append(bytes(asset.m_Script).decode("utf-8"))
    return text[0], text[1]


def compile_story(pack: dict, chapter: dict) -> tuple[str, str, dict, set[str]]:
    episode, area = chapter["episode"], chapter["chapter"]
    name = script_name(episode, area)
    require(chapter["script_name"] == name and chapter["id"] == f"story/1/{episode}/{area}"
            and chapter["source"] == "author_completed" and not chapter["choice_points"],
            f"{name}: unexpected chapter identity or source")
    pages = chapter["pages"]
    require([page["phase"] for page in pages] == [
        phase for phase in PHASES for _ in range(1 if phase == "battle" else 2)
    ], f"{name}: phase order/coverage differs")
    for index, page in enumerate(pages):
        expected_mode = "battle_annotation" if page["phase"] == "battle" else "message"
        require(page["render_mode"] == expected_mode and page["source"] == "author_completed" and
                page["next"] == (pages[index + 1]["id"] if index + 1 < len(pages) else None),
                f"{name}: invalid page link or provenance")
    sections = [pack["audit"]["sections"][f"{episode}_{area}_{slot}"] for slot in range(1, 16)]
    require([row["stepCount"] for row in sections] == [1] * 14 + [-1], f"{name}: unexpected step counts")
    speakers = pack["speakers"]
    portraits = {actor: row["portrait"] for actor, row in speakers.items() if row["portrait"]}
    _, xml, messages, refs, missing = compile_chapter(
        dict(chapter, _speakers=speakers, _branches=pack["branches"], _visual_names={}),
        portraits, set(portraits.values()), sections[0]["bgImage"], 15, journey_step=8,
    )
    require(not missing and all(isinstance(ref, str) for ref in refs), f"{name}: unresolved script reference")
    return name, xml, messages, refs


def verify_story(chapter: dict, name: str, xml: str, table: str) -> None:
    root = ET.fromstring(xml)
    base = name.rsplit("_", 1)[0]
    require(root.tag == "root" and [child.tag for child in root] == [
        name, *(f"{base}_{suffix}" for suffix in ("pending", "explore", "completed"))
    ], f"{name}: entry points differ")
    for child in list(root)[1:]:
        require(len(child) == 1 and child[0].get("id") == "playScript" and
                child[0].findtext("value_list/string") == name, f"{name}: invalid recovery entry")
    main = root[0]
    labels = [n.get("id") for n in main if n.tag == "label"]
    require(len(set(labels)) == len(labels) and all(n.findtext("id") in labels for n in main.iter("goto")),
            f"{name}: duplicate label or unresolved jump")
    pages = [p for p in chapter["pages"] if p["render_mode"] == "message"]
    require(json.loads(table) == {"message": {p["id"]: {"JP": p["text_cn"] + "@"} for p in pages}},
            f"{name}: string table differs from reviewed manuscript")
    require([n.get("id") for n in main.iter("message")] == [p["id"] for p in pages],
            f"{name}: rendered order differs from reviewed manuscript")
    steps = list(main.findall(".//call[@id='quest_stepNext']/value_list"))
    require(len(steps) == 1 and [(n.tag, n.text) for n in steps[0]] == [
        ("var", "exploreBG"), ("var", "nextBG")
    ], f"{name}: native step requires both real handles")
    require(len(main.findall(".//call[@id='quest_transitionBattle']")) == 1,
            f"{name}: duplicate battle transition")
    for mode in ("manual", "simple", "full"):
        zero_mp_trace(list(main), mode)


def native_check(assembly: Path, managed: Path, texts: Path) -> dict:
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    runner = texts / "check-story.exe"
    subprocess.run([str(csc), "/nologo", f"/out:{runner}", str(ROOT / "tools/check_story_ch35_native.cs")],
                   check=True, capture_output=True)
    result = subprocess.run([str(runner), str(assembly), str(managed), str(texts)],
                            capture_output=True, text=True)
    require(result.returncode == 0, "client parser failed: " + result.stderr.strip())
    return dict(json.loads(result.stdout), assembly_sha256=digest(assembly.read_bytes()))


def build(templates: Path, assembly: Path, managed: Path, output: Path) -> dict:
    output = output.resolve()
    require(not any(output.is_relative_to(p.resolve()) for p in (ROOT, templates, managed, assembly.parent)),
            "output must be outside the checkout and all input directories")
    require(not output.exists() and output.parent.is_dir(), "a new output with an existing parent is required")
    pack = json.loads(SOURCE.read_bytes())
    require([(c["episode"], c["chapter"]) for c in pack["chapters"]] == list(CHAPTERS),
            "the 30 chapters must be present in canonical order")
    template = templates / bundle_file(script_name(1, 1))
    baseline = []
    for episode in (1, 2):
        for area in range(1, 11):
            name = script_name(episode, area)
            blob = (templates / bundle_file(name)).read_bytes()
            xml, table = read_bundle(blob, name)
            require(ET.fromstring(xml)[0].tag == name and bool(json.loads(table)["message"]),
                    f"{name}: earlier patrol reference is not a script pair")
            baseline.append(dict(script=name, sha256=digest(blob)))

    records = []
    with TemporaryDirectory() as scratch:
        texts = Path(scratch)
        staged = []
        for chapter in pack["chapters"]:
            name, xml, messages, refs = compile_story(pack, chapter)
            blob = bundle(template, name, xml, messages)
            actual_xml, table = read_bundle(blob, name)
            verify_story(chapter, name, actual_xml, table)
            require(blob == bundle(template, name, xml, messages), f"{name}: pack is not deterministic")
            (texts / f"{name}.xml").write_bytes(actual_xml.encode("utf-8"))
            (texts / f"{name}.json").write_bytes(table.encode("utf-8"))
            relative = f"stq/{bundle_file(name)}"
            records.append(dict(chapter=chapter["id"], bundle=name.rsplit("_", 1)[0], file=relative,
                                sha256=digest(blob), bytes=len(blob), messages=len(messages),
                                provenance="author_completed", objects=[name, name + "_stringtable.json"],
                                references=sorted(refs)))
            staged.append((relative, blob))
        proof = native_check(assembly.resolve(), managed.resolve(), texts)

    manifest = dict(schema="story-ch35-script-bundles-v1", prior_author_completed=baseline,
                    manuscript_sha256=digest(SOURCE.read_bytes()), client_parser=proof, files=records)
    with TemporaryDirectory(prefix=".story-ch35-build-", dir=output.parent) as scratch:
        stage = Path(scratch) / "package"
        (stage / "author_completed/stq").mkdir(parents=True)
        for relative, blob in staged:
            (stage / "author_completed" / relative).write_bytes(blob)
        write_json(stage / "script-manifest.json", manifest)
        stage.rename(output)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("templates", "assembly", "managed", "output"):
        parser.add_argument(f"--{option}", required=True, type=Path)
    args = parser.parse_args()
    manifest = build(args.templates, args.assembly, args.managed, args.output)
    print(json.dumps(manifest["client_parser"]))


if __name__ == "__main__":
    main()
