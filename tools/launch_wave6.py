"""Installed local client entry. Uses the existing gateway and client files."""
from __future__ import annotations

import argparse
from contextlib import closing
import http.client
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
MODES = ("borderless1080", "window900", "legacy720", "original")
NOT_READY = "本地后端未就绪，请先启动本地测试服。"
WRONG_INSTANCE = "实例身份不符，请切换到当前客户端对应的本地测试服。"


def check_status(instance: str) -> None:
    try:
        with closing(http.client.HTTPConnection("127.0.0.1", 80, timeout=5)) as connection:
            connection.request("GET", "/client/status")
            with connection.getresponse() as response:
                if response.status != 200:
                    raise RuntimeError(f"{NOT_READY} HTTP {response.status}")
                content_type = response.getheader("Content-Type", "").partition(";")[0].strip().lower()
                if content_type != "application/json":
                    raise RuntimeError(f"{NOT_READY} 状态接口未返回 JSON。")
                status = json.load(response)
    except (OSError, http.client.HTTPException) as exc:
        raise RuntimeError(f"{NOT_READY} 无法连接或读取 80 端口。") from exc
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise RuntimeError(f"{NOT_READY} 状态接口的 JSON 无效。") from exc
    if not isinstance(status, dict) or status.get("service") != "onisoul-stub" or status.get("status") != "up":
        raise RuntimeError(f"{NOT_READY} 状态接口未确认服务可用。")
    if status.get("environment") != "local-test" or status.get("instance_id") != instance:
        raise RuntimeError(WRONG_INSTANCE)


def main(argv: list[str] | None = None, *, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description="启动本地测试客户端。")
    parser.add_argument("mode", nargs="?", default="legacy720", choices=MODES)
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args(argv)
    try:
        try:
            settings = json.loads((root / "wave6-local.json").read_text(encoding="utf-8-sig"))
            instance = settings["instance_id"]
            if not isinstance(instance, str) or not instance:
                raise ValueError("missing instance")
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise RuntimeError("本地启动配置无效，请检查 wave6-local.json 的实例 ID。") from exc
        check_status(instance)
        launcher = root / "OniSoulWindow.exe"
        if not launcher.is_file() or not (root / f"{args.mode}.exe").is_file():
            raise RuntimeError(f"本地客户端缺少启动文件，请检查 OniSoulWindow.exe 和 {args.mode}.exe。")
        if args.check_only:
            print(f"本地测试服实例校验通过，{args.mode} 启动入口可用。")
        else:
            subprocess.Popen([str(launcher), str(root), args.mode], cwd=root)
    except (OSError, RuntimeError) as exc:
        message = str(exc) if isinstance(exc, RuntimeError) else "无法启动本地客户端，请检查启动文件和权限。"
        try:
            with (root / "本地测试-启动错误.log").open("a", encoding="utf-8") as output:
                print(message, file=output)
        except OSError:
            pass
        if sys.stderr is not None:
            print(message, file=sys.stderr)
        elif not args.check_only and sys.platform == "win32":
            from ctypes import windll

            windll.user32.MessageBoxW(None, message, "鬼武者魂－本地测试", 0x10)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
