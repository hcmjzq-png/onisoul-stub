"""Windows debug tool for the existing local-test OniSoul runtime."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import sys
from time import time
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    import tkinter as tk


class RaidDebug:
    def __init__(self, config_path: Path) -> None:
        settings = json.loads(config_path.read_text(encoding="utf-8-sig"))
        self.debug_settings = settings
        sys.path.insert(0, str(Path(settings["repo"]).resolve()))
        from tools.game_environments import Environments, get_json, validate_health

        environment = Environments(config_path)
        self.gateway_logs = environment.logs / "local-test-gateway-capture"
        self.check_server = lambda: validate_health(
            get_json(18082, timeout=2), "local-test", environment.settings["local_instance"])
        self.check_server()
        local_env = environment.local_env()
        for key in os.environ.keys() - local_env.keys():
            del os.environ[key]
        os.environ.update(local_env)

        from app import db
        from app.business.gameplay import GameplayService
        from app.business.local_compat.local_character_debug import LocalCharacterDebug
        from app.business.local_compat.local_equip_debug import LocalEquipDebug, NAMESPACE as equipment_namespace
        from app.business.local_compat.local_inventory_debug import LocalInventoryDebug, NAMESPACE as inventory_namespace
        from app.business.local_compat.local_lottery import LocalLottery, NAMESPACE as lottery_namespace
        from app.business.local_compat.local_production_debug import LocalProductionDebug, NAMESPACE as production_namespace
        from app.business.local_compat.local_raid_debug import NAMESPACE, RaidScenario
        from app.business.local_compat.local_state_debug import LocalStateDebug, NAMESPACE as state_namespace
        from app.business.collection_rewards import CollectionServices, NAMESPACE as collection_reward_namespace
        from app.business.local_compat.local_migration import LocalMigration, NAMESPACE as migration_namespace
        from app.business.local_compat.local_navigator import LocalNavigator, NAMESPACE as navigator_namespace
        from app.business.local_compat.local_paid_booster import LocalPaidBooster, NAMESPACE as paid_namespace
        from app.business.local_compat.local_national_power import LocalNationalPower, NAMESPACE as national_namespace
        from app.business.local_compat.local_gigantic import LocalGigantic
        from app.business.local_compat.local_cog_login import LocalCogLogin
        from app.business.local_compat.local_player_reset import LocalPlayerReset
        from app.business.local_compat.local_turf_campaign import LocalTurfCampaign
        from app.business.social_services import SocialServices
        from app.business.raid_battles import PURPLE_SOUL, STARTER, RaidBattles

        self.db = db
        self.raid_namespace = NAMESPACE
        gameplay = GameplayService()
        self.catalog = gameplay.catalog
        self.lottery_namespace = lottery_namespace
        self.inventory_namespace = inventory_namespace
        self.production_namespace = production_namespace
        self.equipment_namespace = equipment_namespace
        self.state_namespace = state_namespace
        self.collection_reward_namespace = collection_reward_namespace
        self.collection_rewards = CollectionServices(gameplay)
        self.migration_namespace = migration_namespace
        self.migration = LocalMigration(gameplay)
        self.navigator_namespace = navigator_namespace
        self.navigator = LocalNavigator(gameplay)
        self.paid_namespace = paid_namespace
        self.paid_booster = LocalPaidBooster(gameplay)
        self.national_namespace = national_namespace
        self.national = LocalNationalPower(gameplay)
        self.gigantic = LocalGigantic(gameplay)
        self.cog_login = LocalCogLogin()
        self.player_reset = LocalPlayerReset(gameplay)
        self.state_debug = LocalStateDebug(gameplay, SocialServices(gameplay))
        self.turf_campaign = LocalTurfCampaign(gameplay)
        self.lottery = LocalLottery(gameplay)
        self.inventory = LocalInventoryDebug(gameplay)
        self.production = LocalProductionDebug(gameplay)
        self.equipment = LocalEquipDebug(gameplay)
        self.characters = LocalCharacterDebug(gameplay)
        self.scenario = RaidScenario(RaidBattles(gameplay), STARTER, PURPLE_SOUL)
        self.name = self.scenario.raid.message("monsterMessage", self.scenario.definition["name"])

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
                    OR EXISTS (SELECT 1 FROM shared_records r WHERE r.namespace IN (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        AND r.record_key = p.player_id
                        AND JSON_UNQUOTE(JSON_EXTRACT(r.state_json, '$.active')) = 'true'))
                ORDER BY name, p.player_id
            """, (time(), self.raid_namespace, self.lottery_namespace, self.inventory_namespace,
                  self.production_namespace, self.equipment_namespace, self.characters.namespace,
                  self.state_namespace, self.collection_reward_namespace, self.migration_namespace,
                  self.navigator_namespace, self.paid_namespace, self.national_namespace))
            return [(row["player_id"], row["name"]) for row in cur.fetchall()]

    def view(self, player_id: str, namespace: str | None = None) -> tuple[dict, dict]:
        with self.db.connection() as con, con.cursor() as cur:
            cur.execute("""
                SELECT p.state_json, r.state_json AS checkpoint
                FROM players p LEFT JOIN shared_records r
                    ON r.namespace = %s AND r.record_key = p.player_id
                WHERE p.player_id = %s
            """, (namespace or self.raid_namespace, player_id))
            row = cur.fetchone()
        if row is None:
            raise ValueError("本地角色已不存在。")
        return json.loads(row["state_json"]), json.loads(row["checkpoint"] or "{}")

    def only_session_player(self, player_id: str) -> bool:
        with self.db.connection() as con, con.cursor() as cur:
            cur.execute("SELECT DISTINCT player_id FROM sessions WHERE expires_at > %s", (time(),))
            return {row["player_id"] for row in cur.fetchall()} == {player_id}

    def local_request(self, api: str, player_id: str, params: dict) -> dict:
        self.check_server()
        with self.db.connection() as con, con.cursor() as cur:
            cur.execute("""
                SELECT token FROM sessions WHERE player_id = %s AND expires_at > %s
                ORDER BY last_seen DESC LIMIT 1
            """, (player_id, time()))
            session = cur.fetchone()
        if not session:
            raise ValueError("请先登录本地客户端并进入主城。")
        payload = {**params, "token": session["token"]}
        with closing(HTTPConnection("127.0.0.1", 18082, timeout=4)) as connection:
            connection.request("POST", f"/api/{api}", json.dumps(payload), {"Content-Type": "application/json"})
            with connection.getresponse() as response:
                status, body = response.status, json.load(response)
        if status != 200 or body.get("succeeded") is False or body.get("errorReason"):
            raise ValueError(body.get("errorReason") or body.get("message") or "本地调试请求失败。")
        return body

    def prepare(self, player_id: str) -> None:
        from app.business.local_compat.local_raid_debug import API

        body = self.local_request(API, player_id, {"monsterId": self.scenario.boss, "options": {"rescue": False}})
        if body.get("succeeded") is not True:
            raise ValueError("恶鬼生成请求失败。")

    def restore(self, player_id: str, *, original: bool = False) -> None:
        self.check_server()
        self.scenario.restore(player_id, original=original)


def raid_panel(root: tk.Widget, backend: RaidDebug, current_id: Callable) -> Callable:
    import tkinter as tk
    from tkinter import messagebox, ttk

    from app.business.local_compat.local_raid_debug import points

    scenario = backend.scenario
    panel = tk.Frame(root, background="#111b28", padx=22, pady=18)
    panel.pack(fill="both", expand=True)
    panel.columnconfigure(1, weight=1)

    def label(parent, value, size=10, color="#edf3f9", background="#111b28"):
        return tk.Label(parent, **value, font=("Microsoft YaHei UI", size), fg=color,
                        bg=background, anchor="w", justify="left")

    label(panel, {"text": "恶鬼出战"}, 19).grid(row=0, columnspan=3, sticky="w")
    label(panel, {"text": f"本地测试服   ·   1 级 {backend.name}   ·   出战消耗 {scenario.definition['costBp']} 点"},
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
    for title, action, confirm in (("准备恶鬼", backend.prepare, False), ("恢复战前", backend.restore, True),
                                    ("还原原状态", lambda pid: backend.restore(pid, original=True), True)):
        button = ttk.Button(controls, text=title, command=lambda selected=action, ask=confirm: change(selected, ask))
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
            hp = scenario.encounter(player).get("hp")
            active = record.get("active", False)
            prepared = record.get("prepared", {}) if active else {}
            current = (scenario.definition["minHp"] if prepared else None, hp,
                       prepared.get("bp", {}).get("point"), points(player)["point"])
            for value, number in zip(values, current):
                value.set(f"{number:,}" if number is not None else "—")
            feeds = scenario.settlements(player, prepared) if active else []
            if feeds:
                status.set("已结算")
                instruction.set("想重跑时先关闭战果并回到城下町，再点「恢复战前」。")
                last = scenario.result(feeds[-1])
            elif active:
                status.set("等待出战")
                instruction.set("重新打开「恶鬼罗刹」，选择出战。数字没变时，在游戏页头右键重新载入。")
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

    def change(action, confirm):
        if confirm and not messagebox.askyesno("确定恢复？", "恢复会撤回本轮恶鬼战果和奖励。确定继续？",
                                               default="no", icon="warning", parent=root):
            return
        try:
            action(current_id())
            feedback.set("操作已完成。回主城重新打开恶鬼罗刹查看。")
        except Exception as exc:
            feedback.set(str(exc))
        refresh()

    return refresh


def desktop(root: tk.Tk, backend: RaidDebug) -> None:
    import tkinter as tk
    from tkinter import ttk

    if __package__:
        from .local_character_panel import character_panel
        from .local_equip_panel import card_panel
        from .local_inventory_panel import inventory_panel
        from .local_production_panel import production_panel
        from .local_quest_panel import quest_panel
        from .local_state_panel import state_panel
        from .local_test_workbench import workbench
        from .local_native_panel import native_panel
        from .local_player_panel import friendly_error, home_panel
    else:
        from local_character_panel import character_panel
        from local_equip_panel import card_panel
        from local_inventory_panel import inventory_panel
        from local_production_panel import production_panel
        from local_quest_panel import quest_panel
        from local_state_panel import state_panel
        from local_test_workbench import workbench
        from local_native_panel import native_panel
        from local_player_panel import friendly_error, home_panel

    root.title("鬼武者魂 · 本地测试工具")
    root.geometry("940x685")
    root.minsize(900, 660)
    root.configure(background="#111b28", padx=14, pady=12)
    style = ttk.Style(root)
    style.configure("TButton", font=("Microsoft YaHei UI", 10))
    style.configure("TCombobox", font=("Microsoft YaHei UI", 10))
    header = tk.Frame(root, background="#111b28")
    header.pack(fill="x", pady=(0, 9))
    tk.Label(header, text="本地测试服 · 角色", fg="#edf3f9", bg="#111b28",
             font=("Microsoft YaHei UI", 10)).pack(side="left", padx=(0, 10))
    role = ttk.Combobox(header, state="readonly")
    role.pack(side="left", fill="x", expand=True)
    ttk.Button(header, text="刷新角色", command=lambda: load_accounts()).pack(side="left", padx=(10, 0))
    error = tk.StringVar()
    tk.Label(root, textvariable=error, fg="#ffc895", bg="#111b28").pack(side="bottom", anchor="w")
    pages = ttk.Notebook(root)
    pages.pack(fill="both", expand=True)
    home, work, individual, native = (ttk.Frame(pages) for _ in range(4))
    pages.add(home, text="首页 · 常用操作")
    pages.add(individual, text="细项工具")
    pages.add(work, text="整轮玩法测试")
    pages.add(native, text="游戏内工具与按键")
    tabs = ttk.Notebook(individual)
    tabs.pack(fill="both", expand=True)
    raid_tab, inventory_tab, quest_tab, production_tab, equip_tab, character_tab, state_tab = (
        ttk.Frame(tabs) for _ in range(7))
    tabs.add(raid_tab, text="恶鬼罗刹")
    tabs.add(inventory_tab, text="补发物品")
    tabs.add(quest_tab, text="物语进度")
    tabs.add(production_tab, text="生产计时")
    tabs.add(equip_tab, text="装备生成")
    tabs.add(character_tab, text="武将生成")
    tabs.add(state_tab, text="存档细项")
    ids = []

    def current_id():
        index = role.current()
        return ids[index] if 0 <= index < len(ids) else None

    def open_story():
        tabs.select(quest_tab)
        pages.select(individual)

    refresh_character, prefill_character = character_panel(character_tab, backend, current_id)

    def open_character(base=None, skill=None):
        refresh_character()
        prefill_character(base, skill)
        tabs.select(character_tab)
        pages.select(individual)

    refresh_home = home_panel(home, backend, current_id, open_story, open_character)
    refresh_workbench = workbench(work, backend, current_id)
    refresh_native = native_panel(native, backend, current_id)
    panels = (raid_panel(raid_tab, backend, current_id), inventory_panel(inventory_tab, backend, current_id),
              quest_panel(quest_tab, backend, current_id),
              production_panel(production_tab, backend, current_id),
              card_panel(equip_tab, backend, current_id, backend.equipment),
              refresh_character,
              state_panel(state_tab, backend, current_id))

    def refresh(_=None):
        if pages.select() == str(home):
            refresh_home()
            return
        if pages.select() == str(work):
            refresh_workbench()
            return
        if pages.select() == str(native):
            refresh_native()
            return
        selected = tabs.select()
        if selected:
            panels[tabs.index(selected)]()

    def load_accounts():
        try:
            selected = current_id()
            accounts = backend.accounts()
            ids[:] = [pid for pid, _ in accounts]
            names = Counter(name for _, name in accounts)
            order = Counter()
            labels = []
            for _, name in accounts:
                order[name] += 1
                labels.append(f"{name}（同名角色 {order[name]}）" if names[name] > 1 else name)
            role["values"] = labels
            if selected in ids:
                role.current(ids.index(selected))
            elif len(ids) == 1:
                role.current(0)
            else:
                role.set("")
            error.set("")
            refresh()
        except Exception as exc:
            error.set(friendly_error(exc))

    def poll():
        try:
            refresh()
        finally:
            root.after(1500, poll)

    pages.bind("<<NotebookTabChanged>>", refresh)
    tabs.bind("<<NotebookTabChanged>>", refresh)
    role.bind("<<ComboboxSelected>>", refresh)
    load_accounts()
    root.after(2500, poll)


def main() -> int:
    import tkinter as tk
    from tkinter import messagebox

    default_config = Path(os.environ["LOCALAPPDATA"]) / "OniSoul/environments/profiles.local.json"
    parser = argparse.ArgumentParser(description="打开原 PC 客户端的本地测试工作台。")
    parser.add_argument("--config", type=Path, default=default_config)
    args = parser.parse_args()
    root = tk.Tk()
    root.withdraw()
    try:
        desktop(root, RaidDebug(args.config))
    except Exception as exc:
        messagebox.showerror("本地测试工具启动失败", str(exc), parent=root)
        root.destroy()
        return 1
    root.deiconify()
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
