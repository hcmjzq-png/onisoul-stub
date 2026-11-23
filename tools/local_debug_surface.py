"""Install/restore the F8 bundle on the existing local-test runtime only."""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import shutil
import sys


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def health(settings: dict) -> None:
    with closing(HTTPConnection("127.0.0.1", 18082, timeout=4)) as connection:
        connection.request("GET", "/client/status")
        with connection.getresponse() as response:
            value = json.load(response)
            if (response.status != 200 or value.get("service") != "onisoul-stub"
                    or value.get("status") != "up" or value.get("environment") != "local-test"
                    or value.get("instance_id") != settings["local_instance"]):
                raise ValueError("本地测试服身份不符，未修改客户端包。")


def target_path(settings: dict) -> Path:
    root = Path(settings["runtime_root"]).resolve()
    patrol = root / "assets/pc/patrol-first-two"
    target = (patrol / "app.unity3d" if (patrol / "active.json").is_file()
              else root / "assets/pc/web/client/app.unity3d")
    if target.is_symlink() or not target.resolve().is_relative_to(root):
        raise ValueError("客户端包不在既有本地测试端目录内。")
    return target


def recorded_target(settings: dict, value: dict) -> Path:
    root = Path(settings["runtime_root"]).resolve()
    target = root / value["target"]
    if target.is_symlink() or not target.resolve().is_relative_to(root / "assets/pc"):
        raise ValueError("回退目标不在现有本地资源目录内。")
    return target


def served_digest() -> str:
    with closing(HTTPConnection("127.0.0.1", 18082, timeout=15)) as connection:
        connection.request("GET", "/client/app.unity3d?debugSurfaceVerify=1")
        with connection.getresponse() as response:
            if response.status != 200:
                raise ValueError("本地代理未能下发客户端包。")
            return hashlib.sha256(response.read()).hexdigest()


def state_path(settings: dict) -> Path:
    return Path(settings["runtime_root"]) / "backups/debug-surface/installed.local.json"


def status(settings: dict) -> dict:
    record = state_path(settings)
    if not record.exists():
        return {"installed": False, "message": "尚未安装 F8 控制台"}
    value = json.loads(record.read_text(encoding="utf-8"))
    current = digest(recorded_target(settings, value))
    installed = current == value["sha256"]
    return {"installed": installed, "message": "F8 控制台已安装" if installed else "客户端包已改变，保留回退记录",
            "sha256": current, "record": str(record)}


def replace(target: Path, source: Path) -> None:
    staging = target.with_name(target.name + ".debug.tmp")
    created = False
    try:
        # The exclusive create also refuses concurrent installers.
        with staging.open("xb") as stream:
            created = True
            with source.open("rb") as original:
                shutil.copyfileobj(original, stream)
        os.replace(staging, target)
    finally:
        if created and staging.exists():
            staging.unlink()


def install(settings: dict, bundle: Path) -> dict:
    health(settings)
    target = target_path(settings)
    manifest = json.loads(bundle.with_suffix(".manifest.json").read_text(encoding="utf-8"))
    if manifest.get("local_instance") != settings["local_instance"]:
        raise ValueError("补丁对应的本地实例不符。")
    if digest(bundle) != manifest["sha256"] or digest(target) != manifest["source_sha256"]:
        raise ValueError("构建产物或本地原包摘要已改变，请从当前原包重新构建。")
    if served_digest() != manifest["source_sha256"]:
        raise ValueError("本地代理实际下发包与安装目标不符，未修改任何包。")
    record = state_path(settings)
    if record.exists() and status(settings)["installed"]:
        raise ValueError("已安装控制台；先回退当前版本。")
    record.parent.mkdir(parents=True, exist_ok=True)
    backup = record.parent / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".unity3d")
    with backup.open("xb") as stream, target.open("rb") as original:
        shutil.copyfileobj(original, stream)
    value = {"sha256": manifest["sha256"], "source_sha256": manifest["source_sha256"], "backup": str(backup),
             "target": str(target.relative_to(Path(settings["runtime_root"]).resolve()))}
    # Persist recovery information before replacing the active bundle.
    record.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    replace(target, bundle)
    try:
        if served_digest() != manifest["sha256"]:
            raise ValueError("替换后的代理回包摘要不符。")
    except (OSError, ValueError):
        if digest(target) == manifest["sha256"]:
            replace(target, backup)
        raise
    return status(settings)


def rollback(settings: dict) -> dict:
    health(settings)
    record = state_path(settings)
    value = json.loads(record.read_text(encoding="utf-8"))
    backup = Path(value["backup"])
    root = record.parent.resolve()
    if not backup.resolve().is_relative_to(root) or digest(backup) != value["source_sha256"]:
        raise ValueError("备份位置或摘要不符，保留当前包。")
    target = recorded_target(settings, value)
    if digest(target) != value["sha256"]:
        raise ValueError("当前客户端包已改变，拒绝覆盖其他改动。")
    replace(target, backup)
    record.rename(record.with_name("restored-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".local.json"))
    return {"installed": False, "message": "已还原安装前客户端包；在原客户端页头 Reload 后生效。"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "install", "rollback"))
    parser.add_argument("--config", type=Path, default=Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "OniSoul/environments/profiles.local.json")
    parser.add_argument("--bundle", type=Path)
    args = parser.parse_args()
    settings = json.loads(args.config.read_text(encoding="utf-8-sig"))
    if args.action == "install" and args.bundle is None:
        parser.error("install requires --bundle")
    value = install(settings, args.bundle) if args.action == "install" else rollback(settings) if args.action == "rollback" else status(settings)
    print(json.dumps(value, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1)
