"""Install/restore the F8 bundle on the existing local-test runtime only."""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime
import hashlib
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import shutil
import sys

from app.transport.patrol_assets import presentation_file


LAYERS = {"debug-surface": "F8 控制台", "castle-perk": "城下町特典补丁",
          "booster-scene": "卡包场景补丁", "booster-scene-update": "原生卡包联调补丁"}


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
    target = root / "assets/pc/web/client/app.unity3d"
    if (patrol / "active.json").is_file():
        overlay = presentation_file(patrol, "app.unity3d")
        target = overlay[0] / overlay[1] if overlay else patrol / "app.unity3d"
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


def state_path(settings: dict, *, layer: str = "debug-surface") -> Path:
    if layer not in LAYERS:
        raise ValueError("未知的客户端补丁。")
    return Path(settings["runtime_root"]) / "backups" / layer / "installed.local.json"


def presentation_manifest(target: Path) -> Path:
    return target.with_name("presentation-manifest.json")


def status(settings: dict, *, layer: str = "debug-surface") -> dict:
    record = state_path(settings, layer=layer)
    name = LAYERS[layer]
    if not record.exists():
        return {"installed": False, "message": f"尚未安装 {name}"}
    value = json.loads(record.read_text(encoding="utf-8"))
    target = recorded_target(settings, value)
    current = digest(target)
    installed = current == value["sha256"]
    if installed and (overlay := value.get("presentation")):
        manifest = presentation_manifest(target)
        installed = manifest.is_file() and digest(manifest) == overlay["sha256"]
    return {"installed": installed, "message": f"{name}已安装" if installed else "客户端包已改变，保留回退记录",
            "sha256": current, "record": str(record)}


def replace(target: Path, source: Path | bytes) -> None:
    staging = target.with_name(target.name + ".debug.tmp")
    created = False
    try:
        # The exclusive create also refuses concurrent installers.
        with staging.open("xb") as stream:
            created = True
            if isinstance(source, bytes):
                stream.write(source)
            else:
                with source.open("rb") as original:
                    shutil.copyfileobj(original, stream)
        os.replace(staging, target)
    finally:
        if created and staging.exists():
            staging.unlink()


def apply_files(changes: list[tuple[Path, bytes, bytes]], served_after: str) -> None:
    applied = []
    try:
        for target, before, after in changes:
            if target.read_bytes() != before:
                raise ValueError("本地资源刚刚有其他修改，已保留当前版本。")
            replace(target, after)
            applied.append((target, before, after))
        if served_digest() != served_after:
            raise ValueError("替换后的代理回包摘要不符。")
    except (OSError, ValueError, HTTPException):
        for target, before, after in reversed(applied):
            if target.read_bytes() == after:
                replace(target, before)
        raise


def install(settings: dict, bundle: Path, *, layer: str = "debug-surface") -> dict:
    health(settings)
    target = target_path(settings)
    manifest = json.loads(bundle.with_suffix(".manifest.json").read_text(encoding="utf-8"))
    if manifest.get("local_instance") != settings["local_instance"]:
        raise ValueError("补丁对应的本地实例不符。")
    if bool(manifest.get("native_booster")) != (layer in {"booster-scene", "booster-scene-update"}):
        raise ValueError("原生卡包客户端和场景资源须一起安装。")
    if digest(bundle) != manifest["sha256"] or digest(target) != manifest["source_sha256"]:
        raise ValueError("构建产物或本地原包摘要已改变，请从当前原包重新构建。")
    if served_digest() != manifest["source_sha256"]:
        raise ValueError("本地代理实际下发包与安装目标不符，未修改任何包。")
    record = state_path(settings, layer=layer)
    if record.exists() and status(settings, layer=layer)["installed"]:
        raise ValueError("已安装此补丁；先回退当前版本。")
    record.parent.mkdir(parents=True, exist_ok=True)
    backup = record.parent / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".unity3d")
    original, updated = target.read_bytes(), bundle.read_bytes()
    if hashlib.sha256(original).hexdigest() != manifest["source_sha256"] or hashlib.sha256(updated).hexdigest() != manifest["sha256"]:
        raise ValueError("原包或新包在安装过程中变了，请重新核对。")
    with backup.open("xb") as stream:
        stream.write(original)
    value = {"sha256": manifest["sha256"], "source_sha256": manifest["source_sha256"], "backup": str(backup),
             "target": str(target.relative_to(Path(settings["runtime_root"]).resolve()))}
    changes = [(target, original, updated)]
    if target.parent.name == "presentation" and target.parent.parent.name == "patrol-first-two":
        auxiliary = presentation_manifest(target)
        old = auxiliary.read_bytes()
        previous = json.loads(old)
        app_entry, = [row for row in previous["files"] if row.get("file") == target.name]
        if (app_entry.get("sha256"), app_entry.get("bytes")) != (manifest["source_sha256"], len(original)):
            raise ValueError("演出校验清单已改变，请重新核对在用版本。")
        app_entry.update(bytes=len(updated), sha256=manifest["sha256"])
        new = (json.dumps(previous, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        auxiliary_backup = backup.with_suffix(".presentation.json")
        with auxiliary_backup.open("xb") as stream:
            stream.write(old)
        value["presentation"] = {"backup": str(auxiliary_backup), "source_sha256": hashlib.sha256(old).hexdigest(),
                                 "sha256": hashlib.sha256(new).hexdigest()}
        changes.append((auxiliary, old, new))
    # Persist recovery information before replacing the active bundle.
    previous_record = record.read_bytes() if record.is_file() else None
    record.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    try:
        apply_files(changes, manifest["sha256"])
    except (OSError, ValueError, HTTPException):
        if previous_record is not None:
            replace(record, previous_record)
        raise
    return status(settings, layer=layer)


def rollback(settings: dict, *, layer: str = "debug-surface") -> dict:
    health(settings)
    record = state_path(settings, layer=layer)
    value = json.loads(record.read_text(encoding="utf-8"))
    backup = Path(value["backup"])
    root = record.parent.resolve()
    if not backup.resolve().is_relative_to(root) or digest(backup) != value["source_sha256"]:
        raise ValueError("备份位置或摘要不符，保留当前包。")
    target = recorded_target(settings, value)
    if digest(target) != value["sha256"]:
        raise ValueError("当前客户端包已改变，拒绝覆盖其他改动。")
    changes = [(target, target.read_bytes(), backup.read_bytes())]
    if overlay := value.get("presentation"):
        auxiliary = presentation_manifest(target)
        auxiliary_backup = Path(overlay["backup"])
        if (not auxiliary_backup.resolve().is_relative_to(root) or digest(auxiliary_backup) != overlay["source_sha256"]
                or digest(auxiliary) != overlay["sha256"]):
            raise ValueError("演出包校验清单或备份已改变，已保留当前版本。")
        changes.append((auxiliary, auxiliary.read_bytes(), auxiliary_backup.read_bytes()))
    apply_files(changes, value["source_sha256"])
    record.rename(record.with_name("restored-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".local.json"))
    return {"installed": False, "message": "已还原安装前客户端包；在原客户端页头 Reload 后生效。"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "install", "rollback"))
    parser.add_argument("--config", type=Path, default=Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "OniSoul/environments/profiles.local.json")
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--layer", choices=("debug-surface", "castle-perk"), default="debug-surface")
    args = parser.parse_args()
    settings = json.loads(args.config.read_text(encoding="utf-8-sig"))
    if args.action == "install" and args.bundle is None:
        parser.error("install requires --bundle")
    action = {"install": install, "rollback": rollback, "status": status}[args.action]
    positional = (settings, args.bundle) if args.action == "install" else (settings,)
    value = action(*positional, layer=args.layer)
    print(json.dumps(value, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1)
