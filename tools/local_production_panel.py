"""Show local production timer changes and their available rollback."""
from __future__ import annotations

from datetime import datetime
import tkinter as tk
from tkinter import ttk
from typing import Callable, TYPE_CHECKING

if TYPE_CHECKING:
    from tools.local_raid_debug import RaidDebug


def production_panel(parent: tk.Widget, backend: RaidDebug, current_id: Callable) -> Callable:
    panel = tk.Frame(parent, background="#111b28", padx=20, pady=14)
    panel.pack(fill="both", expand=True)
    tk.Label(panel, text="建筑生产计时", fg="#edf3f9", bg="#111b28", anchor="w",
             font=("Microsoft YaHei UI", 18)).pack(fill="x")
    status = tk.StringVar()
    tk.Label(panel, textvariable=status, fg="#90e2cb", bg="#111b28", anchor="w", justify="left",
             font=("Microsoft YaHei UI", 10), wraplength=480).pack(fill="x", pady=(6, 10))
    table = ttk.Frame(panel)
    table.pack(fill="both", expand=True)
    scroll = ttk.Scrollbar(table)
    timers = ttk.Treeview(table, show="headings", columns=("building", "before", "after"), height=7,
                          yscrollcommand=scroll.set)
    scroll.configure(command=timers.yview)
    for key, label, width in (("building", "建筑（位置）", 240), ("before", "原到期时间", 125),
                              ("after", "加速后", 120)):
        timers.heading(key, text=label)
        timers.column(key, width=width, stretch=key == "building")
    timers.pack(side="left", fill="both", expand=True)
    scroll.pack(side="right", fill="y")
    footer = tk.Frame(panel, background="#111b28")
    footer.pack(fill="x", pady=(10, 0))
    start = ttk.Button(footer, text="当前生产立即到期")
    restore = ttk.Button(footer, text="恢复原计时")
    keep = ttk.Button(footer, text="保留当前状态并结束")
    for button in (start, restore, keep):
        button.pack(side="left", padx=(0, 8))
    feedback = tk.StringVar()
    tk.Label(panel, textvariable=feedback, fg="#ffc895", bg="#111b28", anchor="w", justify="left",
             font=("Microsoft YaHei UI", 10), wraplength=480).pack(fill="x", pady=(4, 0))
    visible = None

    def display_time(timestamp):
        return datetime.fromtimestamp(timestamp).strftime("%m-%d %H:%M:%S")

    def refresh() -> None:
        nonlocal visible
        player_id = current_id()
        try:
            _, record = backend.view(player_id, backend.production_namespace) if player_id else ({}, {})
        except Exception as exc:
            status.set(str(exc))
            return
        active = bool(record.get("active"))
        changes = record.get("changes", {}) if active else {}
        start.state(["!disabled"] if player_id and not active else ["disabled"])
        for control in (restore, keep):
            control.state(["!disabled"] if active else ["disabled"])
        if visible == (player_id, changes):
            return
        visible = (player_id, changes)
        timers.delete(*timers.get_children())
        if active:
            for key, change in changes.items():
                label = change.get("label") or f"建筑 {key}"
                timers.insert("", "end", values=(f"{label}（{change['x']}, {change['y']}）",
                                                 display_time(change["before"]), display_time(change["after"])))
            status.set(f"已让 {len(changes)} 项生产到期。重新进入城下町查看，可在收获前恢复。")
        else:
            status.set("先在原客户端开工，再让城下町正在倒计时的生产到期。" if player_id
                       else "请先登录本地客户端并选择角色。")

    def change(action, confirmation):
        try:
            backend.check_server()
            feedback.set(confirmation(action(current_id())))
        except Exception as exc:
            feedback.set(str(exc))
        refresh()

    service = backend.production

    def accelerate(player_id):
        backend.local_request("debug/debugAccelerateProduceTask", player_id, {})
        _, record = backend.view(player_id, backend.production_namespace)
        return record.get("changes", {}) if record.get("active") else {}

    start.configure(command=lambda: change(accelerate, lambda result: "" if result else "当前没有正在倒计时的生产。"))
    restore.configure(command=lambda: change(lambda player: service.finish(player, restore=True),
                                               lambda _: "已恢复原到期时间。"))
    keep.configure(command=lambda: change(lambda player: service.finish(player, restore=False),
                                            lambda _: "已保留当前生产状态并结束调试。"))
    return refresh
