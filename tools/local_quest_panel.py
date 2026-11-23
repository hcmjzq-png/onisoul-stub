"""Read the chapters used by the local client's quest menu."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, TYPE_CHECKING

if TYPE_CHECKING:
    from tools.local_raid_debug import RaidDebug


def quest_panel(parent: tk.Widget, backend: RaidDebug, current_id: Callable) -> Callable:
    from app.business.local_quest_debug import QUEST_FLAGS

    panel = tk.Frame(parent, background="#111b28", padx=20, pady=14)
    panel.pack(fill="both", expand=True)
    tk.Label(panel, text="物语完成进度", fg="#edf3f9", bg="#111b28", anchor="w",
             font=("Microsoft YaHei UI", 18)).pack(fill="x")
    status = tk.StringVar(value="")
    tk.Label(panel, textvariable=status, fg="#90e2cb", bg="#111b28", anchor="w",
             font=("Microsoft YaHei UI", 10), wraplength=490, justify="left").pack(fill="x", pady=(6, 10))
    columns = ("quest", "1", "2", "3", "4", "5")
    results = ttk.Treeview(panel, show="headings", columns=columns, height=7)
    for column in columns:
        results.heading(column, text="物语" if column == "quest" else f"第{column}章")
        results.column(column, width=154 if column == "quest" else 66, stretch=column == "quest")
    results.pack(fill="both", expand=True)
    button = ttk.Button(panel, text="读取主线完成标记")
    button.pack(anchor="w", pady=(12, 0))
    displayed_player = None

    def refresh() -> None:
        nonlocal displayed_player
        player_id = current_id()
        button.state(["!disabled"] if player_id else ["disabled"])
        if displayed_player != player_id:
            results.delete(*results.get_children())
            displayed_player = player_id
            status.set("" if player_id else "请先登录本地客户端并选择角色。")

    def query() -> None:
        results.delete(*results.get_children())
        try:
            titles = backend.story_titles()
            body = backend.quest_request(QUEST_FLAGS, current_id(), "story")
            for name, chapters in sorted(body.items()):
                if not name.startswith("quest_") or not isinstance(chapters, dict):
                    continue
                marks = []
                for column in columns[1:]:
                    value = chapters.get(f"chapter{column}")
                    marks.append("已完成" if value == 1 else "未标记" if value == 0 else "—")
                results.insert("", "end", values=(titles.get(name, name), *marks))
            status.set("已读取当前角色的完成标记。" if results.get_children() else "该角色暂无主线完成标记。")
        except Exception as exc:
            status.set(str(exc))

    button.configure(command=query)
    return refresh
