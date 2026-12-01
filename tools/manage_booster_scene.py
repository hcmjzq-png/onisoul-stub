"""Install or roll back the native booster scene in the existing local-test client."""
from __future__ import annotations

import argparse
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from tools import local_debug_surface as client
from tools.port_ps3_booster_scene import SOURCES


LAYER = "booster-scene"
UPDATE_LAYER = "booster-scene-update"
FILENAMES = {f"{key}.unity3d": fingerprint for key, fingerprint in SOURCES.items()}


def bundle_paths(settings: dict) -> dict[str, Path]:
    root = Path(settings["runtime_root"]).resolve()
    directory = root / "assets/pc/bundles/scene"
    if not directory.is_dir() or directory.resolve() != directory:
        raise ValueError("既有本地场景资源目录不可用。")
    return {name: directory / name for name in FILENAMES}


def served_digest(name: str, instance: str) -> str:
    with closing(HTTPConnection("127.0.0.1", 80, timeout=15)) as gateway:
        gateway.request("GET", "/client/status")
        with gateway.getresponse() as response:
            status = json.load(response)
            if (response.status != 200 or status.get("environment") != "local-test"
                    or status.get("instance_id") != instance):
                raise ValueError("80 端口未连接同一本地测试服。")
        gateway.request("GET", f"/client/pc/jp/assets/scene/{name}")
        with gateway.getresponse() as response:
            if response.status != 200:
                raise ValueError(f"本地代理无法读取场景包 {name}。")
            return sha256(response.read()).hexdigest()


def create_bundle(target: Path, content: bytes) -> None:
    with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        stage = Path(stream.name)
        try:
            stream.write(content)
            stream.close()
            os.link(stage, target)  # Publish atomically without replacing an existing bundle.
        finally:
            stream.close()
            stage.unlink()


def remove_installed(paths: dict[str, Path], checksums: dict[str, str]) -> None:
    for name, path in paths.items():
        if path.is_symlink() or (path.exists() and client.digest(path) != checksums[name]):
            raise ValueError(f"场景包 {name} 已改变，保留当前资源。")
    for path in paths.values():
        path.unlink(missing_ok=True)


def install(settings: dict, candidate: Path) -> dict:
    client.health(settings)
    paths = bundle_paths(settings)
    record = client.state_path(settings, layer=LAYER)
    journal = record.with_name("scenes.local.json")
    if record.exists() or journal.exists() or any(path.exists() or path.is_symlink() for path in paths.values()):
        raise ValueError("已有卡包场景或回退记录，已保留当前文件。")
    manifest = json.loads((candidate / "manifest.json").read_bytes())
    if set(manifest) != set(FILENAMES):
        raise ValueError("场景发布包应包含原生场景和预制件两份清单。")
    checksums, bundles = {}, {}
    for name, original in FILENAMES.items():
        data = (candidate / name).read_bytes()
        checked = sha256(data).hexdigest()
        if manifest[name]["source_sha256"] != original or manifest[name]["sha256"] != checked:
            raise ValueError(f"场景来源或输出摘要不同：{name}")
        checksums[name], bundles[name] = checked, data

    journal.parent.mkdir(parents=True, exist_ok=True)
    with journal.open("x", encoding="utf8") as stream:
        json.dump(checksums, stream, indent=2)
    created = {}
    try:
        for name, path in paths.items():
            create_bundle(path, bundles[name])
            created[name] = path
            if served_digest(name, settings["local_instance"]) != checksums[name]:
                raise ValueError(f"本地代理下发的场景包摘要不同：{name}")
        result = client.install(settings, candidate / "app.unity3d", layer=LAYER)
    except Exception:
        if not record.exists():
            remove_installed(created, checksums)
            journal.unlink()
        raise
    return {**result, "scenes": checksums}


def rollback(settings: dict) -> dict:
    client.health(settings)
    if client.state_path(settings, layer=UPDATE_LAYER).exists():
        client.rollback(settings, layer=UPDATE_LAYER)
    paths = bundle_paths(settings)
    record = client.state_path(settings, layer=LAYER)
    journal = record.with_name("scenes.local.json")
    checksums = json.loads(journal.read_bytes())
    if set(checksums) != set(paths):
        raise ValueError("卡包场景回退记录与实际路径不符。")
    if record.exists():
        value = json.loads(record.read_bytes())
        current = client.digest(client.recorded_target(settings, value))
        if current == value["source_sha256"] and client.served_digest() == current:
            # An interrupted install may have saved its recovery record before
            # replacing the active bundle. The compat client is already served.
            record.rename(record.with_name("unapplied-" + Path(value["backup"]).stem + ".local.json"))
        else:
            client.rollback(settings, layer=LAYER)
    remove_installed(paths, checksums)
    journal.unlink()
    return {"installed": False}


def update(settings: dict, candidate: Path) -> dict:
    """Update just the app while keeping the previously installed scene pair."""
    client.health(settings)
    if not client.status(settings, layer=LAYER)["installed"]:
        raise ValueError("当前客户端与原生场景安装记录不符。")
    journal = client.state_path(settings, layer=LAYER).with_name("scenes.local.json")
    checksums = json.loads(journal.read_bytes())
    for name, path in bundle_paths(settings).items():
        if path.is_symlink() or client.digest(path) != checksums[name]:
            raise ValueError(f"场景包 {name} 与安装记录不符。")
        if served_digest(name, settings["local_instance"]) != checksums[name]:
            raise ValueError(f"本地代理下发的场景包 {name} 与安装记录不符。")
    return client.install(settings, candidate / "app.unity3d", layer=UPDATE_LAYER)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "update", "rollback-update", "rollback"))
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--config", type=Path, default=Path(os.environ["LOCALAPPDATA"]) / "OniSoul/environments/profiles.local.json")
    args = parser.parse_args()
    if args.action in {"install", "update"} and args.candidate is None:
        parser.error(f"{args.action} requires --candidate")
    settings = json.loads(args.config.read_text(encoding="utf-8-sig"))
    if args.action in {"install", "update"}:
        result = (install if args.action == "install" else update)(settings, args.candidate)
    elif args.action == "rollback-update":
        result = client.rollback(settings, layer=UPDATE_LAYER)
    else:
        result = rollback(settings)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
