"""Read the chapters used by the local client's quest menu."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, TYPE_CHECKING

if TYPE_CHECKING:
    from tools.local_raid_debug import RaidDebug


def quest_panel(parent: tk.Widget, backend: RaidDebug, current_id: Callable) -> Callable:
    from app.business.local_compat.local_quest_debug import DEBUG_FRONT, FORCE_PROGRESS, PATROL_STATE, QUEST_FLAGS, QUEST_OPEN, revoke_front

    panel = tk.Frame(parent, background="#111b28", padx=20, pady=14)
    panel.pack(fill="both", expand=True)
    tk.Label(panel, text="物语完成进度", fg="#edf3f9", bg="#111b28", anchor="w",
             font=("Microsoft YaHei UI", 18)).pack(fill="x")
    status = tk.StringVar(value="")
    tk.Label(panel, textvariable=status, fg="#90e2cb", bg="#111b28", anchor="w",
             font=("Microsoft YaHei UI", 10), wraplength=490, justify="left").pack(fill="x", pady=(6, 10))
    columns = ("quest", "1", "2", "3", "4", "5")
    table = ttk.Frame(panel)
    table.pack(fill="both", expand=True)
    scroll = ttk.Scrollbar(table)
    results = ttk.Treeview(table, show="headings", columns=columns, height=7, yscrollcommand=scroll.set)
    scroll.configure(command=results.yview)
    for column in columns:
        results.heading(column, text="物语" if column == "quest" else f"第{column}章")
        results.column(column, width=154 if column == "quest" else 66, stretch=column == "quest")
    results.pack(side="left", fill="both", expand=True)
    scroll.pack(side="right", fill="y")
    controls = tk.Frame(panel, background="#111b28")
    controls.pack(fill="x", pady=(12, 0))
    button = ttk.Button(controls, text="读取主线完成标记")
    prepare = ttk.Button(controls, text="准备主线进度")
    button.pack(side="left", padx=(0, 10))
    prepare.pack(side="left")
    target = tk.Frame(panel, background="#111b28")
    target.pack(fill="x", pady=(10, 0))
    tk.Label(target, text="领内巡检篇", fg="#edf3f9", bg="#111b28",
             font=("Microsoft YaHei UI", 10)).pack(side="left", padx=(0, 8))
    chapter = ttk.Combobox(target, width=6, state="readonly", values=("第1话", "第2话"))
    area = ttk.Combobox(target, width=6, state="readonly", values=tuple(f"第{n}章" for n in range(1, 11)))
    for field in (chapter, area):
        field.current(0)
        field.pack(side="left", padx=(0, 6))
    jump = ttk.Button(target, text="放行到此处")
    revoke = ttk.Button(target, text="撤销放行")
    jump.pack(side="left", padx=(0, 6))
    revoke.pack(side="left")
    revoke.state(["disabled"])
    displayed_player = None

    def refresh() -> None:
        nonlocal displayed_player
        player_id = current_id()
        for control in (button, prepare, jump):
            control.state(["!disabled"] if player_id else ["disabled"])
        if displayed_player != player_id:
            results.delete(*results.get_children())
            displayed_player = player_id
            revoke.state(["disabled"])
            if player_id:
                query()
            else:
                status.set("请先登录本地客户端并选择角色。")

    def query() -> bool:
        results.delete(*results.get_children())
        try:
            titles = backend.story_titles()
            player_id = current_id()
            body = backend.local_request(QUEST_FLAGS, player_id, {"questType": "story"})
            player, _ = backend.view(player_id)
            front = player.get(DEBUG_FRONT)
            revoke.state(["!disabled"] if front else ["disabled"])
            patrol = player.get(PATROL_STATE, {}).get("areas", {})
            for name, chapters in sorted(body.items()):
                if not name.startswith("quest_") or not isinstance(chapters, dict):
                    continue
                marks = []
                for column in columns[1:]:
                    value = chapters.get(f"chapter{column}")
                    if value == 1 and name == "quest_1_0001" and front and int(column) < front["chapter"]:
                        completed = all(patrol.get(f"{column}_{number}", {}).get("complete") for number in range(1, 11))
                        marks.append("已完成" if completed else "调试放行")
                    else:
                        marks.append("已完成" if value == 1 else "未标记" if value == 0 else "—")
                results.insert("", "end", values=(titles.get(name, name), *marks))
            if front:
                status.set(f"已放行到第{front['chapter']}话第{front['area']}章。请重新进入原客户端的物语。")
            else:
                status.set("已读取当前角色的完成标记。" if results.get_children() else "该角色暂无主线完成标记。")
            return True
        except Exception as exc:
            status.set(str(exc))
            return False

    def open_story() -> None:
        try:
            body = backend.local_request(QUEST_OPEN, current_id(), {"questType": "story"})
            if not query():
                return
            if body.get("addWork") is True:
                status.set("已准备主线进度。")
            elif body.get("addWork") is False:
                status.set("正常接口确认无需新建主线记录。")
        except Exception as exc:
            status.set(str(exc))

    def jump_to() -> None:
        try:
            backend.local_request(FORCE_PROGRESS, current_id(), {"questType": "story", "questId": 1,
                                                                 "chapter": chapter.current() + 1, "area": area.current() + 1})
            query()
        except Exception as exc:
            status.set(str(exc))

    def remove_jump() -> None:
        try:
            backend.check_server()
            revoke_front(current_id())
            if query():
                status.set("已撤销调试放行。请重新进入原客户端的物语。")
        except Exception as exc:
            status.set(str(exc))

    button.configure(command=query)
    prepare.configure(command=open_story)
    jump.configure(command=jump_to)
    revoke.configure(command=remove_jump)
    return refresh
