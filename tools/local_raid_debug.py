"""Windows debug tool for the existing local-test OniSoul runtime."""
from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from copy import deepcopy
from pathlib import Path
import sys
from time import time
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    import tkinter as tk


NAMESPACE = "local_raid_debug_v1"
RAIDS = "localRaidV1"
POINTS = "raidBossPoint"
PURPLE = "purple"


def points(player: dict) -> dict:
    return player["actionPoints"]["battlePoint"]


def snapshot(player: dict) -> dict:
    return deepcopy({
        "ledger": player.get(RAIDS), "bp": points(player), "score": player.get(POINTS),
        "purple": player["souls"].get(PURPLE),
        "tactics": {code: row["amount"] for code, row in player["tactics"].items()},
    })


def restore_field(box: dict, key: str, value: int | None) -> None:
    if value is None:
        box.pop(key, None)
    else:
        box[key] = value


class RaidDebug:
    def __init__(self, config_path: Path) -> None:
        settings = json.loads(config_path.read_text(encoding="utf-8-sig"))
        sys.path.insert(0, str(Path(settings["repo"]).resolve()))
        from tools.game_environments import Environments, get_json, validate_health

        environment = Environments(config_path)
        self.check_server = lambda: validate_health(
            get_json(18082, timeout=2), "local-test", environment.settings["local_instance"])
        self.check_server()
        local_env = environment.local_env()
        for key in os.environ.keys() - local_env.keys():
            del os.environ[key]
        os.environ.update(local_env)

        from app import db, state
        from app.business.action_points import RECOVER_INTERVAL
        from app.business.gameplay import GameplayService
        from app.business.local_inventory_debug import LocalInventoryDebug, NAMESPACE as inventory_namespace
        from app.business.local_lottery import LocalLottery, NAMESPACE as lottery_namespace
        from app.business.local_production_debug import LocalProductionDebug, NAMESPACE as production_namespace
        from app.business.raid_battles import RaidBattles, STARTER, PURPLE_SOUL

        self.db, self.state = db, state
        self.boss, self.soul_item, self.recover_interval = STARTER, PURPLE_SOUL, RECOVER_INTERVAL
        gameplay = GameplayService()
        self.catalog = gameplay.catalog
        self.lottery_namespace = lottery_namespace
        self.inventory_namespace = inventory_namespace
        self.production_namespace = production_namespace
        self.lottery = LocalLottery(gameplay)
        self.inventory = LocalInventoryDebug(gameplay)
        self.production = LocalProductionDebug(gameplay)
        self._quest_registry = None
        self.raid = RaidBattles(gameplay)
        self.definition = self.raid.definition("raidBoss", self.boss)
        self.name = self.raid.message("monsterMessage", self.definition["name"])

    def quest_request(self, api: str, player_id: str, quest_type: str) -> dict:
        self.check_server()
        if self._quest_registry is None:
            from app import paths
            from app.business.local_original_event import active_release
            from app.main import build_registry

            self._quest_registry = build_registry(active_release(Path(paths.PC_BUNDLE_DIR).parent))
        status, body = self._quest_registry.dispatch(api, {"questType": quest_type}, {"playerId": player_id})
        if status != 200 or body.get("succeeded") is False or body.get("errorReason"):
            raise ValueError(body.get("errorReason") or body.get("message") or "物语接口暂不可用。")
        return body

    def story_titles(self) -> dict[str, str]:
        from app.tables import MissingTableError, UnknownTableError

        index = self.catalog.load("quest_1_index")
        try:
            messages = self.catalog.load("quest_1_indexMessage.json")
        except (MissingTableError, UnknownTableError):
            messages = {}
        return {f"quest_1_{row['questNo']:04d}": messages.get(row["questTitle"], {}).get("tw")
                or f"主线 {row['questNo']}" for row in index.values() if row["chapterNo"] == 1}

    def accounts(self) -> list[tuple[str, str]]:
        with self.db.connection() as con, con.cursor() as cur:
            cur.execute("""
                SELECT p.player_id, CONVERT(p.username_key USING utf8mb4) AS name
                FROM players p
                WHERE p.username_key IS NOT NULL AND (
                    EXISTS (SELECT 1 FROM sessions s WHERE s.player_id = p.player_id AND s.expires_at > %s)
                    OR EXISTS (SELECT 1 FROM shared_records r WHERE r.namespace IN (%s, %s, %s, %s)
                        AND r.record_key = p.player_id
                        AND JSON_UNQUOTE(JSON_EXTRACT(r.state_json, '$.active')) = 'true'))
                ORDER BY name, p.player_id
            """, (time(), NAMESPACE, self.lottery_namespace, self.inventory_namespace, self.production_namespace))
            return [(row["player_id"], row["name"]) for row in cur.fetchall()]

    def view(self, player_id: str, namespace: str = NAMESPACE) -> tuple[dict, dict]:
        with self.db.connection() as con, con.cursor() as cur:
            cur.execute("""
                SELECT p.state_json, r.state_json AS checkpoint
                FROM players p LEFT JOIN shared_records r
                    ON r.namespace = %s AND r.record_key = p.player_id
                WHERE p.player_id = %s
            """, (namespace, player_id))
            row = cur.fetchone()
        if row is None:
            raise ValueError("本地角色已不存在。")
        return json.loads(row["state_json"]), json.loads(row["checkpoint"] or "{}")

    def encounter(self, player: dict) -> dict:
        return player.get(RAIDS, {}).get("encounters", {}).get(self.boss, {})

    def spawn(self, player: dict) -> None:
        ledger = self.raid.ledger(player)
        ledger.get("encounters", {}).pop(self.boss, None)
        self.raid.entries(player, {})

    def prepare(self, player_id: str) -> None:
        self.check_server()
        key = (NAMESPACE, player_id)
        with self.state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
            previous = unit.records[key] or {}
            if previous.get("active"):
                raise ValueError("该角色已有测试场景，可以恢复战前或还原原状态。")
            player = unit.players[player_id]
            self.raid.formation(player)
            before = snapshot(player)
            bp = points(player)
            if bp["maxPoint"] < self.definition["costBp"]:
                raise ValueError("角色的恶鬼点上限不足以出战。")
            bp.update(point=max(bp["point"], bp["maxPoint"]), confirmTime=0.0)
            self.spawn(player)
            unit.records[key] = {"_revision": previous.get("_revision", 0), "active": True,
                                 "original": before, "prepared": snapshot(player)}

    def settlements(self, player: dict, prepared: dict) -> list[dict]:
        """Follow the original raid index chain and verify which changes belong to this run."""
        actual = player.get(RAIDS) or {}
        expected = deepcopy(prepared["ledger"])
        encounter = expected["encounters"][self.boss]
        results = []
        while receipt := actual.get("receipts", {}).get(str(encounter["index"])):
            key = str(encounter["index"])
            feed = receipt["feed"]
            defender = feed["information"]["defender"]
            if feed["log"]["defenderId"] != self.boss or defender["initHp"] != encounter["hp"]:
                break
            results.append(feed)
            encounter.update(hp=defender["hp"], index=self.raid.advance_index(expected))
            expected["receipts"][key] = receipt
            if len(expected["receipts"]) > 16:
                del expected["receipts"][min(expected["receipts"], key=int)]
        if actual != expected:
            raise ValueError("这只恶鬼已被其他操作更改，暂时无法安全恢复。")
        return results

    def restore(self, player_id: str, *, original: bool = False) -> None:
        self.check_server()
        key = (NAMESPACE, player_id)
        with self.state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
            record = unit.records[key]
            if not record or not record.get("active"):
                raise ValueError("当前角色没有可恢复的测试场景。")
            player = unit.players[player_id]
            prepared = record["prepared"]
            feeds = self.settlements(player, prepared)
            used = Counter()
            score_gain = purple_gain = 0
            for feed in feeds:
                used.update(feed["information"]["battle"]["usedTactics"]["attacker"].values())
                score_gain += feed["result"].get("point", 0)
                purple_gain += feed["result"]["payment"].get(self.soul_item, 0)
            bp = points(player)
            start_bp = prepared["bp"]["point"]
            spent_bp = max(0, start_bp - self.definition["costBp"] * len(feeds))
            elapsed_recovery = max(0, (int(time()) - int(feeds[0]["log"]["time"]))
                                   // self.recover_interval) if feeds else 0
            ceiling = min(start_bp, spent_bp + elapsed_recovery)
            if (bp["maxPoint"] != prepared["bp"]["maxPoint"] or not spent_bp <= bp["point"] <= ceiling
                    or (player.get(POINTS) or 0) != (prepared["score"] or 0) + score_gain
                    or (player["souls"].get(PURPLE) or 0) != (prepared["purple"] or 0) + purple_gain
                    or any(player["tactics"].get(code, {}).get("amount") != prepared["tactics"][code] - count
                           for code, count in used.items())):
                raise ValueError("恶鬼点、奖励或已消耗的战技发生了其他变化，已保留当前存档。")

            baseline = record["original"] if original else prepared
            next_index = player[RAIDS]["nextIndex"]
            player[RAIDS] = deepcopy(baseline["ledger"]) or {"receipts": {}}
            player[RAIDS]["nextIndex"] = next_index
            player["actionPoints"]["battlePoint"] = deepcopy(baseline["bp"])
            restore_field(player, POINTS, baseline["score"])
            restore_field(player["souls"], PURPLE, baseline["purple"])
            for code in used:
                player["tactics"][code]["amount"] = baseline["tactics"][code]

            if original:
                # Keep the high-water index so delayed requests cannot hit a future encounter.
                unit.records[key] = {"_revision": record["_revision"], "active": False}
            else:
                self.spawn(player)
                record["prepared"] = snapshot(player)
                if feeds:
                    record["previous"] = self.result(feeds[-1])

    def result(self, feed: dict) -> dict:
        damage = feed["result"]["record"]["totalDamage"]["value"]
        return {"damage": damage, "spent": self.definition["costBp"],
                "won": feed["log"]["winner"] == "attacker"}


def raid_panel(root: tk.Widget, backend: RaidDebug, current_id: Callable) -> Callable:
    import tkinter as tk
    from tkinter import ttk

    panel = tk.Frame(root, background="#111b28", padx=22, pady=18)
    panel.pack(fill="both", expand=True)
    panel.columnconfigure(1, weight=1)

    def label(parent, value, size=10, color="#edf3f9", background="#111b28"):
        return tk.Label(parent, **value, font=("Microsoft YaHei UI", size), fg=color,
                        bg=background, anchor="w", justify="left")

    label(panel, {"text": "恶鬼出战"}, 19).grid(row=0, columnspan=3, sticky="w")
    label(panel, {"text": f"本地测试服   ·   Lv.1 {backend.name}   ·   出战消耗 {backend.definition['costBp']} 点"},
          color="#a8c0d2").grid(row=1, columnspan=3, sticky="w", pady=(2, 15))
    data = tk.Frame(panel, background="#1c2a39", padx=14, pady=10)
    data.grid(row=3, columnspan=3, sticky="ew", pady=(14, 10))
    for column in range(3):
        data.columnconfigure(column, weight=1)
    for column, title in enumerate(("状态", "本轮战前", "当前存档")):
        label(data, {"text": title}, color="#a8c0d2", background="#1c2a39").grid(
            row=0, column=column, sticky="w", pady=(0, 6))
    values = [tk.StringVar(value="—") for _ in range(4)]
    for row, title in enumerate(("恶鬼生命", "恶鬼点"), 1):
        label(data, {"text": title}, background="#1c2a39").grid(row=row, column=0, sticky="w")
        for column in (1, 2):
            label(data, {"textvariable": values[(row - 1) * 2 + column - 1]},
                  background="#1c2a39").grid(row=row, column=column, sticky="w")

    status = tk.StringVar()
    instruction = tk.StringVar(value="选择已登录本地客户端的角色。")
    result = tk.StringVar()
    feedback = tk.StringVar()
    for row, variable, color in ((4, status, "#90e2cb"), (5, instruction, "#d3e0ea"),
                                 (6, result, "#a8c0d2"), (8, feedback, "#ffc895")):
        message = label(panel, {"textvariable": variable}, color=color)
        message.configure(wraplength=480)
        message.grid(row=row, columnspan=3, sticky="w", pady=(0, 3))
    controls = tk.Frame(panel, background="#111b28")
    controls.grid(row=7, columnspan=3, sticky="w", pady=(9, 7))
    buttons = []
    for title, action in (("准备恶鬼", backend.prepare), ("恢复战前", backend.restore),
                          ("还原原状态", lambda pid: backend.restore(pid, original=True))):
        button = ttk.Button(controls, text=title, command=lambda selected=action: change(selected))
        button.pack(side="left", padx=(0, 10))
        buttons.append(button)

    def refresh():
        active = False
        player_id = current_id()
        try:
            if not player_id:
                for value in values:
                    value.set("—")
                status.set("等待选择角色")
                instruction.set("在本地客户端登录并进入主城，再刷新角色。")
                result.set("")
                return
            player, record = backend.view(player_id)
            hp = backend.encounter(player).get("hp")
            active = record.get("active", False)
            prepared = record.get("prepared", {}) if active else {}
            current = (backend.definition["minHp"] if prepared else None, hp,
                       prepared.get("bp", {}).get("point"), points(player)["point"])
            for value, number in zip(values, current):
                value.set(f"{number:,}" if number is not None else "—")
            feeds = backend.settlements(player, prepared) if active else []
            if feeds:
                status.set("已结算")
                instruction.set("想重跑时先关闭战果并回到城下町，再点「恢复战前」。")
                last = backend.result(feeds[-1])
            elif active:
                status.set("等待出战")
                instruction.set("重新打开「恶鬼罗刹」，选择出战。若游戏仍显示旧点数，右键页头选 Reload。")
                last = record.get("previous")
            else:
                status.set("待准备")
                instruction.set("点「准备恶鬼」生成满血恶鬼并补足恶鬼点。")
                last = None
            if last:
                outcome = "讨伐成功" if last["won"] else "尚未讨伐"
                result.set(f"最近一场 {outcome} · 累计伤害 {last['damage']:,} · 消耗 {last['spent']} 点")
            else:
                result.set("")
        except Exception as exc:
            status.set("请检查状态")
            instruction.set(str(exc))
            result.set("")
        finally:
            for button, ready in zip(buttons, (player_id and not active, active, active)):
                button.state(["!disabled"] if ready else ["disabled"])

    def change(action):
        try:
            action(current_id())
            feedback.set("")
        except Exception as exc:
            feedback.set(str(exc))
        refresh()

    return refresh


def desktop(root: tk.Tk, backend: RaidDebug) -> None:
    import tkinter as tk
    from tkinter import ttk

    if __package__:
        from .local_inventory_panel import inventory_panel
        from .local_lottery_debug import lottery_panel
        from .local_production_panel import production_panel
        from .local_quest_panel import quest_panel
    else:
        from local_inventory_panel import inventory_panel
        from local_lottery_debug import lottery_panel
        from local_production_panel import production_panel
        from local_quest_panel import quest_panel

    root.title("鬼武者魂 · 本地测试工具")
    root.geometry("600x525")
    root.minsize(565, 500)
    root.configure(background="#111b28", padx=14, pady=12)
    style = ttk.Style(root)
    style.configure("TButton", font=("Microsoft YaHei UI", 10))
    style.configure("TCombobox", font=("Microsoft YaHei UI", 10))
    header = tk.Frame(root, background="#111b28")
    header.pack(fill="x", pady=(0, 9))
    tk.Label(header, text="角色", fg="#edf3f9", bg="#111b28",
             font=("Microsoft YaHei UI", 10)).pack(side="left", padx=(0, 10))
    role = ttk.Combobox(header, state="readonly")
    role.pack(side="left", fill="x", expand=True)
    ttk.Button(header, text="刷新角色", command=lambda: load_accounts()).pack(side="left", padx=(10, 0))
    error = tk.StringVar()
    tk.Label(root, textvariable=error, fg="#ffc895", bg="#111b28").pack(side="bottom", anchor="w")
    tabs = ttk.Notebook(root)
    tabs.pack(fill="both", expand=True)
    raid_tab, lottery_tab, inventory_tab, quest_tab, production_tab = (ttk.Frame(tabs) for _ in range(5))
    tabs.add(raid_tab, text="恶鬼罗刹")
    tabs.add(lottery_tab, text="鬼签抽卡")
    tabs.add(inventory_tab, text="补发物品")
    tabs.add(quest_tab, text="物语进度")
    tabs.add(production_tab, text="生产计时")
    ids = []

    def current_id():
        index = role.current()
        return ids[index] if index >= 0 else None

    panels = (raid_panel(raid_tab, backend, current_id), lottery_panel(lottery_tab, backend, current_id),
              inventory_panel(inventory_tab, backend, current_id), quest_panel(quest_tab, backend, current_id),
              production_panel(production_tab, backend, current_id))

    def refresh(_=None):
        selected = tabs.select()
        if selected:
            panels[tabs.index(selected)]()

    def load_accounts():
        try:
            selected = current_id()
            accounts = backend.accounts()
            ids[:] = [pid for pid, _ in accounts]
            role["values"] = [f"{name}  ({pid})" for pid, name in accounts]
            if selected in ids:
                role.current(ids.index(selected))
            elif len(ids) == 1:
                role.current(0)
            else:
                role.set("")
            error.set("")
            refresh()
        except Exception as exc:
            error.set(str(exc))

    def poll():
        refresh()
        root.after(2500, poll)

    tabs.bind("<<NotebookTabChanged>>", refresh)
    role.bind("<<ComboboxSelected>>", refresh)
    load_accounts()
    root.after(2500, poll)


def main() -> int:
    import tkinter as tk
    from tkinter import messagebox

    default_config = Path(os.environ["LOCALAPPDATA"]) / "OniSoul/environments/profiles.local.json"
    parser = argparse.ArgumentParser(description="在本地测试服准备和恢复恶鬼出战。")
    parser.add_argument("--config", type=Path, default=default_config)
    args = parser.parse_args()
    root = tk.Tk()
    root.withdraw()
    try:
        desktop(root, RaidDebug(args.config))
    except Exception as exc:
        messagebox.showerror("本地恶鬼工具启动失败", str(exc), parent=root)
        root.destroy()
        return 1
    root.deiconify()
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
