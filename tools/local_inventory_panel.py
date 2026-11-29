"""Inventory grants in the local desktop debug tool."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, TYPE_CHECKING

if TYPE_CHECKING:
    from tools.local_raid_debug import RaidDebug


def inventory_panel(parent: tk.Widget, backend: RaidDebug, current_id: Callable) -> Callable:
    service = backend.inventory
    labels = service.targets()
    items = tuple(labels)
    panel = tk.Frame(parent, background="#111b28", padx=20, pady=14)
    panel.pack(fill="both", expand=True)

    def label(text: str = "", *, variable=None, size: int = 10, color: str = "#edf3f9"):
        return tk.Label(panel, text=text, textvariable=variable, fg=color, bg="#111b28",
                        font=("Microsoft YaHei UI", size), anchor="w", justify="left")

    label("补发测试物品", size=18).pack(fill="x")
    label("从列表挑物品并填数量。物品栏满了时，先整理仓库。", color="#a8c0d2").pack(fill="x", pady=(1, 12))
    fields = tk.Frame(panel, background="#111b28")
    fields.pack(fill="x")
    choice = ttk.Combobox(fields, values=list(labels.values()), width=30)
    choice.pack(side="left", padx=(0, 10))
    choice.current(0)
    amount = tk.StringVar(value="1")
    quantity = ttk.Entry(fields, textvariable=amount, width=9)
    quantity.pack(side="left")

    status, feedback = tk.StringVar(), tk.StringVar()
    label(variable=status, color="#90e2cb").pack(fill="x", pady=(12, 4))
    table = ttk.Treeview(panel, show="headings", columns=("item", "before", "after", "current"), height=6)
    for key, title, width in (("item", "物品", 220), ("before", "补发前", 77),
                              ("after", "补发后", 77), ("current", "当前", 77)):
        table.heading(key, text=title)
        table.column(key, width=width, stretch=key == "item", anchor="w")
    table.pack(fill="both", expand=True)
    controls = tk.Frame(panel, background="#111b28")
    controls.pack(fill="x", pady=(10, 0))
    add = ttk.Button(controls, text="补发选中物品")
    restore = ttk.Button(controls, text="撤回本次补发")
    keep = ttk.Button(controls, text="保留并继续")
    add.pack(side="left", padx=(0, 10))
    restore.pack(side="left", padx=(0, 10))
    keep.pack(side="left")
    message = label(variable=feedback, color="#ffc895")
    message.configure(wraplength=490)
    message.pack(fill="x", pady=(4, 0))
    visible = ()
    shown_grant: tuple[str, int] | None = None

    def selected_item() -> str:
        if choice.current() >= 0:
            return items[choice.current()]
        typed = choice.get().strip()
        if typed in labels:
            return typed
        raise ValueError("请从列表选择物品，也可以直接输入物品编号。")

    def refresh(_=None) -> None:
        nonlocal visible, shown_grant
        shown_grant = None
        player_id = current_id()
        active, ready, rows = False, False, ()
        try:
            if not player_id:
                status.set("先登录本地客户端，再刷新角色。")
                return
            player, record = backend.view(player_id, backend.inventory_namespace)
            active = record.get("active", False)
            ready = True
            if active:
                shown_grant = (player_id, record["_revision"])
                status.set("已补发。撤回本次补发，或点「保留并继续」结束撤回记录。")
                entries = record["changes"].items()
                if len(record["quantities"]) == 1:
                    item, count = next(iter(record["quantities"].items()))
                    if item in labels:
                        choice.current(items.index(item))
                        amount.set(str(count))
            else:
                status.set("选择物品和数量后补发。")
                entries = ((selected_item(), {}),)
            values = []
            for code, change in entries:
                current = service.amount(player, code) or 0
                values.append((labels.get(code, code), (change["before"] or 0) if change else "—",
                               change.get("after", "—"), current))
            rows = tuple(values)
        except Exception as exc:
            status.set(str(exc))
        finally:
            add.state(["!disabled"] if ready and not active else ["disabled"])
            restore.state(["!disabled"] if active else ["disabled"])
            keep.state(["!disabled"] if shown_grant is not None else ["disabled"])
            choice.configure(state="disabled" if active else "normal")
            quantity.configure(state="disabled" if active else "normal")
            if rows != visible:
                table.delete(*table.get_children())
                for row in rows:
                    table.insert("", "end", values=row)
                visible = rows

    def run_action(action: Callable[[], object]) -> None:
        try:
            backend.check_server()
            action()
            feedback.set("")
        except Exception as exc:
            feedback.set(str(exc))
        refresh()

    def keep_grant() -> None:
        grant = shown_grant
        if grant is not None:
            run_action(lambda: service.keep(*grant))

    add.configure(command=lambda: run_action(lambda: backend.local_request(
        "debug/addItems", current_id(), {"ids": {selected_item(): int(amount.get())}})))
    restore.configure(command=lambda: run_action(lambda: service.restore(current_id())))
    keep.configure(command=keep_grant)
    choice.bind("<<ComboboxSelected>>", refresh)
    choice.bind("<Return>", refresh)
    return refresh
