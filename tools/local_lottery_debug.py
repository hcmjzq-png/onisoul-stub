"""Ghost-lottery tab in the local debug desktop."""
from __future__ import annotations

from collections import Counter
import tkinter as tk
from tkinter import ttk
from typing import Callable, TYPE_CHECKING

if TYPE_CHECKING:
    from tools.local_raid_debug import RaidDebug


def lottery_panel(parent: tk.Widget, backend: RaidDebug, current_id: Callable) -> Callable:
    service = backend.lottery
    pools = service.pools()
    pool_ids = tuple(pools)
    panel = tk.Frame(parent, background="#111b28", padx=20, pady=14)
    panel.pack(fill="both", expand=True)

    def label(text="", *, variable=None, size=10, color="#edf3f9"):
        return tk.Label(panel, text=text, textvariable=variable, fg=color, bg="#111b28",
                        font=("Microsoft YaHei UI", size), anchor="w", justify="left")

    label("鬼签抽卡", size=18).pack(fill="x")
    label("本地测试奖池 · 每次只准备一笔抽卡", color="#a8c0d2").pack(fill="x", pady=(1, 9))
    fields = tk.Frame(panel, background="#111b28")
    fields.pack(fill="x")
    pool_select = ttk.Combobox(fields, state="readonly", width=18,
                               values=[f"{row['name']}鬼签" for row in pools.values()])
    pool_select.pack(side="left", padx=(0, 9))
    if pool_ids:
        pool_select.current(0)
    count = ttk.Combobox(fields, state="readonly", width=6, values=service.draw_counts())
    count.pack(side="left")
    count.current(0)
    tk.Label(fields, text="抽", fg="#edf3f9", bg="#111b28").pack(side="left", padx=5)

    balance, status, help_text, feedback = (tk.StringVar() for _ in range(4))
    label(variable=balance, color="#d3e0ea").pack(fill="x", pady=(10, 1))
    label(variable=status, color="#90e2cb").pack(fill="x")
    hint = label(variable=help_text, color="#a8c0d2")
    hint.configure(wraplength=490)
    hint.pack(fill="x", pady=(0, 8))

    results = ttk.Frame(panel)
    results.pack(fill="both", expand=True)
    cards = ttk.Treeview(results, show="headings", columns=("card", "rarity", "count"), height=4)
    for column, title, width in (("card", "武将", 255), ("rarity", "稀有度", 80), ("count", "数量", 65)):
        cards.heading(column, text=title)
        cards.column(column, width=width, stretch=column == "card", anchor="w")
    scroll = ttk.Scrollbar(results, orient="vertical", command=cards.yview)
    cards.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    cards.pack(side="left", fill="both", expand=True)

    controls = tk.Frame(panel, background="#111b28")
    controls.pack(fill="x", pady=(10, 0))
    buttons = [ttk.Button(controls, text=title) for title in ("准备资源", "恢复抽前", "还原原状态")]
    for button in buttons:
        button.pack(side="left", padx=(0, 9))
    message = label(variable=feedback, color="#ffc895")
    message.configure(wraplength=490)
    message.pack(fill="x", pady=(3, 0))
    displayed = ()

    def pool_id():
        index = pool_select.current()
        return pool_ids[index] if index >= 0 else None

    def refresh(_=None):
        nonlocal displayed
        player_id = current_id()
        active, receipt, available = False, None, False
        try:
            if not player_id or not pool_id():
                balance.set("")
                status.set("等待选择本地角色" if not player_id else "当前没有开放的卡池")
                help_text.set("先在原客户端登录，再刷新角色。" if not player_id else "")
                return
            player, record = backend.view(player_id, backend.lottery_namespace)
            active = record.get("active", False)
            available = True
            if active:
                if record["pool"] in pool_ids:
                    pool_select.current(pool_ids.index(record["pool"]))
                count.set(record["count"])
                receipt = record.get("receipt")
                name = pools.get(record["pool"], {}).get("name", record["color"])
                current = player["souls"].get(record["color"], 0)
                if receipt:
                    spent = receipt["before"] - receipt["after"]
                    balance.set(f"{name}  {receipt['before']:,} → {receipt['after']:,}  ·  扣除 {spent:,}")
                    status.set(f"已结算 {record['count']} 抽")
                    help_text.set("想重跑时先关掉游戏战果并返回主城，再点「恢复抽前」。")
                else:
                    balance.set(f"{name}  {current:,}  ·  准备前 {record['original'] or 0:,}")
                    status.set(f"等待在原客户端抽 {record['count']} 次")
                    help_text.set("从主城重新打开「鬼签」，按所选卡池和次数正常抽卡。")
            else:
                pool = pools[pool_id()]
                current = player["souls"].get(pool["color"], 0)
                balance.set(f"{pool['name']}  {current:,}  ·  本笔需要 {pool['price'] * int(count.get()):,}")
                status.set("待准备")
                help_text.set("选择卡池和抽数，再点「准备资源」。")
        except Exception as exc:
            status.set("请检查状态")
            help_text.set(str(exc))
        finally:
            for box in (pool_select, count):
                box.configure(state="disabled" if active else "readonly")
            for button, ready in zip(buttons, (available and not active, bool(receipt), active)):
                button.state(["!disabled"] if ready else ["disabled"])
            rows = tuple(Counter((row["name"], row["rarity"]) for row in (receipt or {}).get("items", ())).items())
            if rows != displayed:
                cards.delete(*cards.get_children())
                for (name, rarity), quantity in rows:
                    cards.insert("", "end", values=(name, rarity, quantity))
                displayed = rows

    def change(action: Callable):
        try:
            backend.check_server()
            action(current_id())
            feedback.set("")
        except Exception as exc:
            feedback.set(str(exc))
        refresh()

    buttons[0].configure(command=lambda: change(lambda pid: service.prepare(pid, pool_id(), int(count.get()))))
    buttons[1].configure(command=lambda: change(service.restore))
    buttons[2].configure(command=lambda: change(lambda pid: service.restore(pid, original=True)))
    pool_select.bind("<<ComboboxSelected>>", refresh)
    count.bind("<<ComboboxSelected>>", refresh)
    return refresh
