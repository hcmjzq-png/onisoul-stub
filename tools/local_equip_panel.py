"""Configure and inspect one equipment grant in the local debug tool."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, TYPE_CHECKING

if TYPE_CHECKING:
    from tools.local_raid_debug import RaidDebug


def equip_panel(parent: tk.Widget, backend: RaidDebug, current_id: Callable) -> Callable:
    from app.business.local_equip_debug import API

    service = backend.equipment
    panel = tk.Frame(parent, background="#111b28", padx=20, pady=9)
    panel.pack(fill="both", expand=True)

    def label(parent, text="", *, variable=None, size=10, color="#edf3f9"):
        return tk.Label(parent, text=text, textvariable=variable, fg=color, bg="#111b28",
                        anchor="w", justify="left", font=("Microsoft YaHei UI", size))

    label(panel, "测试装备生成", size=18).pack(fill="x")
    header = tk.Frame(panel, background="#111b28")
    header.pack(fill="x", pady=(6, 6))
    label(header, "装备").pack(side="left", padx=(0, 8))
    choice = ttk.Combobox(header, state="disabled", width=36)
    choice.pack(side="left", fill="x", expand=True)
    defaults = ttk.Button(header, text="恢复默认参数")
    defaults.pack(side="left", padx=(8, 0))

    attributes = tk.Frame(panel, background="#111b28")
    attributes.pack(fill="x")
    status = {}
    for index, (key, title) in enumerate((("grade", "品阶"), ("atk", "基本攻击"), ("def", "基本防御"), ("int", "基本知略"),
                                          ("level", "等级"), ("atkAdd", "追加攻击"), ("defAdd", "追加防御"), ("intAdd", "追加知略"))):
        row, column = divmod(index, 4)
        label(attributes, title).grid(row=row * 2, column=column, sticky="w")
        field = ttk.Entry(attributes, width=11)
        field.grid(row=row * 2 + 1, column=column, sticky="ew", padx=(0, 8), pady=(0, 2))
        attributes.columnconfigure(column, weight=1)
        status[key] = field

    skills_box = ttk.LabelFrame(panel, text="技能与习得品阶")
    skills_box.pack(fill="x", pady=(6, 4))
    skills = []
    for index in range(6):
        row, column = divmod(index, 2)
        fields = ttk.Frame(skills_box, padding=(5, 0))
        fields.grid(row=row, column=column, sticky="ew")
        skills_box.columnconfigure(column, weight=1)
        ttk.Label(fields, text=str(index + 1)).pack(side="left", padx=(0, 5))
        skill = ttk.Combobox(fields, values=("无",), state="readonly", width=15)
        skill.current(0)
        skill.pack(side="left", fill="x", expand=True)
        learning = ttk.Spinbox(fields, from_=1, to=10, width=4)
        learning.set("1")
        learning.pack(side="left", padx=(4, 0))
        skills.append((skill, learning))

    summary, notice = tk.StringVar(), tk.StringVar()
    output = label(panel, variable=summary, color="#90e2cb")
    output.configure(wraplength=490)
    output.pack(fill="x", pady=(4, 0))
    controls = tk.Frame(panel, background="#111b28")
    controls.pack(fill="x", pady=(5, 0))
    create = ttk.Button(controls, text="生成装备")
    recall = ttk.Button(controls, text="撤回本件")
    keep = ttk.Button(controls, text="保留装备并结束")
    for button in (create, recall, keep):
        button.pack(side="left", padx=(0, 8))
    feedback = label(panel, variable=notice, color="#ffc895")
    feedback.configure(wraplength=490)
    feedback.pack(fill="x", pady=(4, 0))
    equipment_names, skill_names = {}, {}
    equipment_codes, skill_codes = (), ()
    displayed = None

    def fill_fields(card: dict) -> None:
        for key, field in status.items():
            field.configure(state="normal")
            field.delete(0, "end")
            field.insert(0, str(card[key]))
        for slot, (skill, learning) in enumerate(skills, 1):
            equipped = card["skills"].get(str(slot))
            skill.current(skill_codes.index(equipped["id"]) + 1 if equipped and equipped["id"] in skill_codes else 0)
            learning.set(str(equipped["learning"]) if equipped else "1")

    def reset_fields(_=None) -> None:
        if choice.current() >= 0:
            fill_fields(service.blueprint(equipment_codes[choice.current()], {}, {}))
            notice.set("")

    def refresh() -> None:
        nonlocal equipment_names, equipment_codes, skill_names, skill_codes, displayed
        player_id = current_id()
        active, ready = False, False
        try:
            if not equipment_codes:
                equipment_names, skill_names = service.names(), service.skill_names()
                equipment_codes, skill_codes = tuple(equipment_names), tuple(skill_names)
                choice.configure(values=[f"{name}　{code}" for code, name in equipment_names.items()])
                if equipment_codes:
                    choice.configure(state="readonly")
                    choice.current(0)
                    for skill, _ in skills:
                        skill.configure(values=["无", *skill_names.values()])
                    reset_fields()
            if not player_id:
                summary.set("请先登录本地客户端并选择角色。")
                return
            player, record = backend.view(player_id, backend.equipment_namespace)
            active = bool(record.get("active"))
            ready = bool(equipment_codes)
            count = len(player.get("equips", {}))
            if active:
                card, instance = record["equipment"], str(record["lastId"])
                name = equipment_names.get(card["baseId"], card["baseId"])
                detail = "、".join(skill_names.get(skill["id"], skill["id"]) for skill in card["skills"].values())
                line = f"已生成 {name} · G{card['grade']} Lv.{card['level']} · 攻 {card['atk']} 防 {card['def']} 智 {card['int']}"
                summary.set(f"{line}\n装备栏 {record['beforeCount']} → {count} 件 · 技能 {detail or '无'}")
                if displayed != (player_id, instance):
                    if card["baseId"] in equipment_codes:
                        choice.current(equipment_codes.index(card["baseId"]))
                    fill_fields(card)
                    notice.set("重新打开原客户端的编成装备栏查看。")
                displayed = (player_id, instance)
            else:
                summary.set(f"当前装备栏 {count} 件。选择装备后可直接生成，也可填写测试参数。")
                displayed = None
        except Exception as exc:
            summary.set(str(exc))
        finally:
            create.state(["!disabled"] if ready and not active else ["disabled"])
            defaults.state(["!disabled"] if ready and not active else ["disabled"])
            choice.configure(state="readonly" if ready and not active else "disabled")
            for field in status.values():
                field.configure(state="normal" if ready and not active else "disabled")
            for skill, learning in skills:
                skill.configure(state="readonly" if ready and not active else "disabled")
                learning.configure(state="normal" if ready and not active else "disabled")
            for button in (recall, keep):
                button.state(["!disabled"] if active else ["disabled"])

    def grant() -> None:
        try:
            options = {str(index): {"id": skill_codes[skill.current() - 1], "learning": learning.get()}
                       for index, (skill, learning) in enumerate(skills, 1) if skill.current() > 0}
            backend.local_request(API, current_id(), {"baseId": equipment_codes[choice.current()],
                                                       "status": {key: field.get() for key, field in status.items()},
                                                       "skills": options})
            refresh()
        except Exception as exc:
            notice.set(str(exc))

    def finish(remove: bool) -> None:
        try:
            backend.check_server()
            service.finish(current_id(), remove=remove)
            notice.set("已撤回。重新打开原客户端的编成装备栏查看。" if remove else "已保留装备并结束测试。")
            refresh()
        except Exception as exc:
            notice.set(str(exc))

    choice.bind("<<ComboboxSelected>>", reset_fields)
    defaults.configure(command=reset_fields)
    create.configure(command=grant)
    recall.configure(command=lambda: finish(True))
    keep.configure(command=lambda: finish(False))
    return refresh
