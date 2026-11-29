"""Configure and inspect a character or equipment grant in the local tool."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, TYPE_CHECKING

if __package__:
    from .local_player_panel import friendly_error, named_results, search_key
else:
    from local_player_panel import friendly_error, named_results, search_key

if TYPE_CHECKING:
    from app.business.local_card_debug import LocalCardDebug
    from tools.local_raid_debug import RaidDebug


def card_panel(parent: tk.Widget, backend: RaidDebug, current_id: Callable, service: LocalCardDebug) -> Callable:
    kind = service.label
    count_unit = "张" if service.kind == "character" else "件"
    panel = tk.Frame(parent, background="#111b28", padx=20, pady=9)
    panel.pack(fill="both", expand=True)

    def label(parent, text="", *, variable=None, size=10, color="#edf3f9"):
        return tk.Label(parent, text=text, textvariable=variable, fg=color, bg="#111b28",
                        anchor="w", justify="left", font=("Microsoft YaHei UI", size))

    label(panel, f"测试{kind}生成", size=18).pack(fill="x")
    header = tk.Frame(panel, background="#111b28")
    header.pack(fill="x", pady=(6, 6))
    label(header, kind).pack(side="left", padx=(0, 8))
    search = tk.StringVar()
    search_fields = []
    if service.kind == "character":
        label(header, "搜索").pack(side="left", padx=(0, 4))
        card_filter = ttk.Entry(header, textvariable=search, width=11)
        card_filter.pack(side="left", padx=(0, 8))
        search_fields.append(card_filter)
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
    skill_search = tk.StringVar()
    skills = []
    for index in range(service.slot_count):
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
    if service.kind == "character":
        ttk.Label(skills_box, text="搜索技能").grid(row=1, column=1, sticky="w", padx=(5, 0))
        skill_filter = ttk.Entry(skills_box, textvariable=skill_search, width=18)
        skill_filter.grid(row=1, column=1, sticky="e", padx=5)
        search_fields.append(skill_filter)

    summary, notice = tk.StringVar(), tk.StringVar()
    output = label(panel, variable=summary, color="#90e2cb")
    output.configure(wraplength=490)
    output.pack(fill="x", pady=(4, 0))
    controls = tk.Frame(panel, background="#111b28")
    controls.pack(fill="x", pady=(5, 0))
    create = ttk.Button(controls, text=f"生成{kind}")
    recall = ttk.Button(controls, text="撤回本件")
    keep = ttk.Button(controls, text=f"保留{kind}并结束")
    for button in (create, recall, keep):
        button.pack(side="left", padx=(0, 8))
    feedback = label(panel, variable=notice, color="#ffc895")
    feedback.configure(wraplength=490)
    feedback.pack(fill="x", pady=(4, 0))
    names, skill_names = {}, {}
    card_labels, skill_labels = {}, {}
    card_options, skill_options = {}, {}
    displayed = None

    def fill_fields(card: dict) -> None:
        for key, field in status.items():
            field.configure(state="normal")
            field.delete(0, "end")
            field.insert(0, str(card[key]))
        for slot, (skill, learning) in enumerate(skills, 1):
            equipped = card["skills"].get(str(slot))
            skill.set(skill_labels.get(equipped["id"], "无") if equipped else "无")
            learning.set(str(equipped["learning"]) if equipped else "1")

    def reset_fields(_=None) -> None:
        base = card_options.get(choice.get())
        if base:
            fill_fields(service.blueprint(base, {}, {}))
            notice.set("")

    def filter_cards(*_) -> None:
        term = search_key(search.get())
        choices = [name for name, code in card_options.items() if term in search_key(name) or term in code.casefold()]
        choice.configure(values=choices)
        if choice.get() not in choices:
            choice.set(choices[0] if choices else "")
            reset_fields()

    def filter_skills(*_) -> None:
        term = search_key(skill_search.get())
        choices = ["无", *(name for name, code in skill_options.items() if term in search_key(name) or term in code.casefold())]
        for skill, _ in skills:
            selected = skill.get()
            current = choices if selected in choices else [*choices, selected]
            skill.configure(values=current)

    def refresh() -> None:
        nonlocal names, skill_names, card_labels, skill_labels, card_options, skill_options, displayed
        player_id = current_id()
        active, ready = False, False
        try:
            if not card_options:
                names, skill_names = service.names(), service.skill_names()
                card_options = choices_with_names(names, kind)
                skill_options = choices_with_names(skill_names, "技能")
                card_labels = {code: name for name, code in card_options.items()}
                skill_labels = {code: name for name, code in skill_options.items()}
                filter_cards()
                filter_skills()
            if not player_id:
                summary.set("请先登录本地客户端并选择角色。")
                return
            player, record = backend.view(player_id, service.namespace)
            active = bool(record.get("active"))
            ready = bool(card_options)
            count = len(player.get(service.inventory, {}))
            if active:
                card, instance = record[service.receipt], str(record["lastId"])
                name = card_labels.get(card["baseId"], f"未命名{kind}")
                detail = "、".join(skill_labels.get(skill["id"], "未命名技能") for skill in card["skills"].values())
                line = f"已生成 {name} · {card['grade']} 阶 {card['level']} 级 · 攻 {card['atk']} 防 {card['def']} 智 {card['int']}"
                summary.set(f"{line}\n{kind}栏 {record['beforeCount']} → {count} {count_unit} · 技能 {detail or '无'}")
                if displayed != (player_id, instance):
                    choice.set(name)
                    fill_fields(card)
                    notice.set(f"重新打开原客户端的编成{kind}栏查看。")
                displayed = (player_id, instance)
            else:
                summary.set(f"当前{kind}栏 {count} {count_unit}。选择{kind}后可直接生成，也可填写测试参数。")
                displayed = None
        except Exception as exc:
            summary.set(friendly_error(exc))
        finally:
            create.state(["!disabled"] if ready and not active else ["disabled"])
            defaults.state(["!disabled"] if ready and not active else ["disabled"])
            choice.configure(state="readonly" if ready and not active else "disabled")
            for field in status.values():
                field.configure(state="normal" if ready and not active else "disabled")
            for field in search_fields:
                field.configure(state="normal" if ready and not active else "disabled")
            for skill, learning in skills:
                skill.configure(state="readonly" if ready and not active else "disabled")
                learning.configure(state="normal" if ready and not active else "disabled")
            for button in (recall, keep):
                button.state(["!disabled"] if active else ["disabled"])

    def grant() -> None:
        try:
            base = card_options.get(choice.get())
            if base is None:
                raise ValueError(f"请先选择{kind}。")
            options = {str(index): {"id": skill_options[skill.get()], "learning": learning.get()}
                       for index, (skill, learning) in enumerate(skills, 1) if skill.get() in skill_options}
            backend.local_request(service.api, current_id(), {"baseId": base,
                                                       "status": {key: field.get() for key, field in status.items()},
                                                       "skills": options})
            refresh()
        except Exception as exc:
            notice.set(friendly_error(exc))

    def finish(remove: bool) -> None:
        try:
            backend.check_server()
            service.finish(current_id(), remove=remove)
            notice.set(f"已撤回。重新打开编成{kind}栏查看。" if remove else f"已保留{kind}并结束测试。")
            refresh()
        except Exception as exc:
            notice.set(friendly_error(exc))

    choice.bind("<<ComboboxSelected>>", reset_fields)
    search.trace_add("write", filter_cards)
    skill_search.trace_add("write", filter_skills)
    defaults.configure(command=reset_fields)
    create.configure(command=grant)
    recall.configure(command=lambda: finish(True))
    keep.configure(command=lambda: finish(False))
    return refresh


def choices_with_names(names: dict[str, str], group: str) -> dict[str, str]:
    choices = named_results(names, "", browse=True, limit=len(names))
    unnamed = sorted(code for code, name in names.items() if not name or name == code)
    choices.update({f"未命名{group} {number}": code for number, code in enumerate(unnamed, 1)})
    return choices
