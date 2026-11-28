"""Read-only cup provenance search; a name match never establishes real artwork."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import zipfile
from tools.card_facelift.batch import write_json
from tools.card_facelift.bundles import request_file, sha, texture_image

LOGICAL = "chara1_01566_01"


def relevant(name: str) -> bool:
    return ("01566" in name or request_file(LOGICAL)[:-8] in name
            or any(token in name for token in ("强化祭品", "強化祭品", "金杯", "金盃")))


def inspect_blob(blob: bytes) -> dict:
    import UnityPy
    textures = []
    for obj in UnityPy.load(blob).objects:
        if obj.type.name == "Texture2D" and LOGICAL in obj.read().m_Name:
            image = texture_image(obj)
            textures.append(dict(name=obj.read().m_Name, size=list(image.size),
                                 alpha_bbox=image.getchannel("A").getbbox(), rgba_sha256=sha(image.tobytes())))
    return dict(sha256=sha(blob), textures=textures)


def search(roots: list[Path], indexes: list[Path]) -> dict:
    files, archives, hits, errors = 0, 0, [], []
    for root in roots:
        if not root.exists():
            errors.append(dict(path=str(root), error="missing search root"))
            continue
        def error(exc):
            errors.append(dict(path=exc.filename, error=str(exc)))
        for folder, dirs, names in os.walk(root, onerror=error):
            dirs[:] = [d for d in dirs if d not in (".git", "node_modules", ".venv", "__pycache__")]
            for name in names:
                files += 1
                path = Path(folder)/name
                if relevant(name):
                    item = dict(path=str(path), evidence="filename candidate only", bytes=path.stat().st_size)
                    if path.suffix.lower() == ".unity3d":
                        try:
                            item["inspection"] = inspect_blob(path.read_bytes())
                        except Exception as exc:
                            item["error"] = str(exc)
                    hits.append(item)
                if path.suffix.lower() == ".zip":
                    archives += 1
                    try:
                        with zipfile.ZipFile(path) as archive:
                            for entry in archive.infolist():
                                if relevant(entry.filename):
                                    item = dict(path=str(path), entry=entry.filename, bytes=entry.file_size,
                                                evidence="archive filename candidate only")
                                    if entry.filename.endswith(".unity3d") and entry.file_size < 50_000_000:
                                        item["inspection"] = inspect_blob(archive.read(entry))
                                    hits.append(item)
                    except Exception as exc:
                        errors.append(dict(path=str(path), error=str(exc)))
    metadata = []
    for path in indexes:
        data = json.loads(path.read_text("utf-8-sig"))
        def walk(value, trail=""):
            if isinstance(value, dict):
                if LOGICAL in str(value) and any(k in value for k in ("textures", "source", "paths")):
                    metadata.append(dict(index=str(path), key=trail, record=value))
                    return
                for key, child in value.items():
                    walk(child, trail+"/"+str(key))
            elif isinstance(value, list):
                for i, child in enumerate(value):
                    walk(child, trail+"/"+str(i))
        walk(data)
    return dict(logical=LOGICAL, roots=[str(p) for p in roots], files_examined=files,
                zip_archives_examined=archives, filename_candidates=hits, metadata_candidates=metadata,
                errors=errors, verified_real_art_sources=[],
                limitation="Unlabelled screenshots cannot be identified by a filename search; no false universal absence claim.",
                substitute_01561_used=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", action="append", type=Path, required=True)
    parser.add_argument("--index", action="append", type=Path, default=[])
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    result = search(args.root, args.index)
    write_json(args.report, result)
    print(json.dumps({k: v for k, v in result.items() if k not in ("filename_candidates", "metadata_candidates")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
