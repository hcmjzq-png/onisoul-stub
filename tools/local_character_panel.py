"""Shared desktop editor and confirmation for local test characters."""
from __future__ import annotations

from dataclasses import dataclass

from app.business.character_skill_policy import AWAKENING_SLOTS
from app.business.local_compat.local_card_debug import ATTRIBUTES, value
from app.business.player_skill_effects import skill_description

if __package__:
    from .local_player_panel import card_choice, choices_with_names, friendly_error, search_key, simplified, sourced_skills
else:
    from local_player_panel import card_choice, choices_with_names, friendly_error, search_key, simplified, sourced_skills


THRESHOLDS = tuple(AWAKENING_SLOTS.values())
ATTRIBUTE_NAMES = ("攻击", "防御", "知略")
EMPTY = "留空"


@dataclass(frozen=True)
class SkillOption:
    code: str
    name: str
    kind: str
    effect: str
    source: str
    priority: int

    @property
    def label(self) -> str:
        return f"{self.name} · {self.code} · {self.kind}"


def skill_options(definitions: dict, names: dict, messages: dict, pool: dict, unique: dict,
                  threshold: int) -> dict[str, SkillOption]:
    result = {}
    for code, row in definitions.items():
        kind = {"battle": "战斗", "politic": "内政"}.get(row.get("type"))
        if not kind:
            continue
        rate = pool.get(code, {})
        if code in unique:
            priority, source = 0, unique[code]
        elif rate.get("rate") or rate.get("rate_credit"):
            priority, source = 1, f"原表 skillRefreshG{threshold} · 刷新池"
        else:
            priority, source = 2, "原技能表 · 此槽来源待验证（本地模拟）"
        effect = " ".join(simplified(skill_description(messages, row)).split())
        result[code] = SkillOption(code, simplified(names.get(code, code)), kind,
                                   effect or "效果说明待验证", simplified(source), priority)
    return result


def search_skills(options: dict[str, SkillOption], term: str, limit: int = 80) -> list[SkillOption]:
    query = search_key(term)
    matches = []
    for option in options.values():
        key = search_key(option.name)
        if (query and (query in key or query in option.code.casefold())) or (not query and option.priority < 2):
            matches.append((query not in (key, option.code.casefold()), option.priority, key, option.code))
    return [options[code] for _, _, _, code in sorted(matches)[:limit]]


def awakening_status(grade: int, learning: int) -> str:
    return "已开眼" if grade >= learning else f"升至 G{learning} 开眼"


def attribute_values(base: str, added: str) -> tuple[int, int]:
    extra = value(added)
    return value(value(base) + extra), extra


def character_panel(parent, backend, current_id):
    import tkinter as tk
    from tkinter import messagebox, ttk

    service = backend.characters
    footer = ttk.Frame(parent, padding=(16, 2, 16, 8))
    footer.pack(side="bottom", fill="x")
    body = ttk.Frame(parent)
    body.pack(fill="both", expand=True)
    viewport = tk.Canvas(body, highlightthickness=0, background=ttk.Style(parent).lookup("TFrame", "background"))
    scrollbar = ttk.Scrollbar(body, orient="vertical", command=viewport.yview)
    scrollbar.pack(side="right", fill="y")
    viewport.pack(side="left", fill="both", expand=True)
    viewport.configure(yscrollcommand=scrollbar.set)
    panel = ttk.Frame(viewport, padding=(16, 8))
    window = viewport.create_window((0, 0), window=panel, anchor="nw")
    viewport.bind("<Configure>", lambda event: viewport.itemconfigure(window, width=event.width))
    panel.bind("<Configure>", lambda _event: viewport.configure(scrollregion=viewport.bbox("all")))
    header = ttk.Frame(panel)
    header.pack(fill="x")
    ttk.Label(header, text="武将").pack(side="left", padx=(0, 6))
    card_query = tk.StringVar()
    card_search = ttk.Entry(header, textvariable=card_query, width=18)
    card_search.pack(side="left", padx=(0, 6))
    card_choice_box = ttk.Combobox(header, state="readonly")
    card_choice_box.pack(side="left", fill="x", expand=True)
    reset = ttk.Button(header, text="恢复白板")
    reset.pack(side="left", padx=(6, 0))

    growth = ttk.LabelFrame(panel, text="品阶与属性", padding=(6, 3))
    growth.pack(fill="x", pady=(5, 0))
    ttk.Label(growth, text="当前品阶").grid(row=0, column=0, sticky="w")
    grade = ttk.Combobox(growth, state="readonly", width=5, values=tuple(f"G{i}" for i in range(1, 11)))
    grade.set("G1")
    grade.grid(row=0, column=1, sticky="w")
    ttk.Label(growth, text="等级").grid(row=0, column=2, sticky="e", padx=(6, 3))
    level_text = tk.StringVar(value="1")
    level = ttk.Spinbox(growth, from_=1, to=50, width=6, textvariable=level_text)
    level.grid(row=0, column=3, sticky="w")
    level_info = tk.StringVar()
    ttk.Label(growth, textvariable=level_info).grid(row=0, column=4, columnspan=4, sticky="w", padx=8)
    ttk.Label(growth, text="基础值 + 追加值 = 总值").grid(row=1, column=0, columnspan=8, sticky="w")
    attributes = {}
    editable = [card_search, level]
    for index, (key, name) in enumerate(zip(ATTRIBUTES, ATTRIBUTE_NAMES)):
        group = ttk.Frame(growth)
        group.grid(row=2, column=index * 3, columnspan=3, sticky="w", padx=(0, 14))
        ttk.Label(group, text=name).pack(side="left", padx=(0, 5))
        base, added, total = tk.StringVar(), tk.StringVar(), tk.StringVar()
        base_entry = ttk.Entry(group, textvariable=base, width=7)
        base_entry.pack(side="left")
        ttk.Label(group, text=" + ").pack(side="left")
        added_entry = ttk.Entry(group, textvariable=added, width=7)
        added_entry.pack(side="left")
        ttk.Label(group, text=" = ").pack(side="left")
        ttk.Label(group, textvariable=total, width=7).pack(side="left")
        attributes[key] = (base, added, total)
        editable.extend((base_entry, added_entry))

    slots = []
    advanced = ttk.Frame(panel)
    advanced_body = ttk.Frame(panel)
    ttk.Label(advanced_body, text="仅用于继承材料或特殊测试复现。勾选后，该槽技能在 G1 开眼。").pack(side="left", padx=(0, 8))
    for index, threshold in enumerate(THRESHOLDS):
        box = ttk.LabelFrame(panel, text=f"G{threshold} 开眼", padding=(6, 3))
        box.pack(fill="x", pady=(4, 0))
        row = ttk.Frame(box)
        row.pack(fill="x")
        progress, query, details = tk.StringVar(), tk.StringVar(), tk.StringVar()
        ttk.Label(row, textvariable=progress, width=15).pack(side="left")
        ttk.Label(row, text="按中文名称或 ID 搜索").pack(side="left", padx=(0, 4))
        entry = ttk.Entry(row, textvariable=query, width=14)
        entry.pack(side="left", padx=(0, 6))
        selected = ttk.Combobox(row, state="readonly", values=(EMPTY,))
        selected.set(EMPTY)
        selected.pack(side="left", fill="x", expand=True)
        ttk.Label(box, textvariable=details, wraplength=805).pack(anchor="w")
        special = tk.BooleanVar()
        toggle = ttk.Checkbutton(advanced_body, text=f"G{threshold} 槽", variable=special)
        toggle.pack(side="left")
        editable.extend((entry, toggle))
        slots.append((query, selected, progress, details, special))
        query.trace_add("write", lambda *_args, i=index: filter_skills(i))
        selected.bind("<<ComboboxSelected>>", lambda _event, i=index: update_slot(i))
        special.trace_add("write", lambda *_args, i=index: update_slot(i))
    advanced.pack(fill="x", pady=(4, 0))
    expand = ttk.Button(advanced, text="展开高级设置")
    expand.pack(side="left")
    summary, notice = tk.StringVar(), tk.StringVar()
    controls = ttk.Frame(footer)
    controls.pack(fill="x", pady=(4, 0))
    create = ttk.Button(controls, text="预览生成")
    recall = ttk.Button(controls, text="撤回本张")
    keep = ttk.Button(controls, text="保留并结束")
    for button in (create, recall, keep):
        button.pack(side="left", padx=(0, 6))
    ttk.Label(controls, textvariable=summary).pack(side="left", padx=6)
    ttk.Label(footer, textvariable=notice, wraplength=805).pack(fill="x", pady=(2, 0))

    names, card_labels = {}, {}
    catalogues = [{} for _ in THRESHOLDS]
    selected_options = [{} for _ in THRESHOLDS]
    skill_tables = None

    def current_grade():
        return int(grade.get()[1:])

    def update_level(*_):
        try:
            current = current_grade()
            cap = service.table("characterGrade")[str(current)]["levelCap"]
            level.configure(to=cap)
            exp, stat_cap = service.level_details(current, value(level_text.get(), 1, cap))
            level_info.set(f"等级上限 {cap} · 经验 {exp} · 每项总值上限 {stat_cap}")
        except (KeyError, ValueError):
            level_info.set("请填写当前品阶范围内的等级。")

    def change_grade(_event=None):
        level_text.set(str(service.table("characterGrade")[str(current_grade())]["levelCap"]))
        for index in range(len(slots)):
            update_slot(index)

    def update_totals(*_):
        for base, added, total in attributes.values():
            try:
                amount, _ = attribute_values(base.get(), added.get())
                total.set(str(amount))
            except ValueError:
                total.set("—")

    def update_slot(index):
        _, selector, progress, details, special = slots[index]
        skill = selected_options[index].get(selector.get())
        learning = 1 if skill and special.get() else THRESHOLDS[index]
        progress.set("G1 已开眼" if learning == 1 else awakening_status(current_grade(), learning))
        details.set(f"{skill.effect}  ｜  {skill.source}" if skill else "")

    def filter_skills(index, preserve=True):
        query, selector, _, _, _ = slots[index]
        previous = selected_options[index].get(selector.get()) if preserve else None
        choices = search_skills(catalogues[index], query.get())
        if previous and previous not in choices:
            choices.append(previous)
        selected_options[index] = {skill.label: skill for skill in choices}
        selector.configure(values=(EMPTY, *selected_options[index]))
        selector.set(previous.label if previous else EMPTY)
        update_slot(index)

    def reset_fields(_event=None):
        base = names.get(card_choice_box.get())
        if not base:
            return
        card = service.blueprint(base, {}, {})
        grade.set("G1")
        level_text.set("1")
        for key, (basic, added, _) in attributes.items():
            basic.set(str(card[key]))
            added.set("0")
        definitions, skill_names, messages, pools = skill_tables
        sources = sourced_skills()
        for index, (threshold, (query, _, _, _, special)) in enumerate(zip(THRESHOLDS, slots)):
            catalogues[index] = skill_options(definitions, skill_names, messages, pools[index],
                                              sources.get((base, threshold), {}), threshold)
            special.set(False)
            query.set("")
            filter_skills(index, preserve=False)
        notice.set("")

    def filter_cards(*_):
        term = search_key(card_query.get())
        matches = [name for name, code in names.items() if term in search_key(name) or term in code.casefold()]
        card_choice_box.configure(values=matches)
        if card_choice_box.get() not in matches:
            card_choice_box.set(matches[0] if matches else "")
            reset_fields()

    def edit_advanced():
        if advanced_body.winfo_manager():
            advanced_body.pack_forget()
            expand.configure(text="展开高级设置")
        else:
            advanced_body.pack(fill="x", after=advanced)
            expand.configure(text="收起高级设置")

    def prefill(base, skill):
        if not base:
            return
        options = card_choice(service, base, skill)
        card_query.set("")
        card_choice_box.set(card_labels[base])
        reset_fields()
        if skill:
            selected_grade = options["status"]["grade"]
            grade.set(f"G{selected_grade}")
            change_grade()
            for request_slot, selected in options["skills"].items():
                index = int(request_slot) - 1
                code = selected["id"]
                slots[index][0].set(code)
                choice = catalogues[index].get(code)
                if choice:
                    slots[index][1].set(choice.label)
                    update_slot(index)

    def refresh():
        nonlocal names, card_labels, skill_tables
        ready = active = False
        try:
            if not names:
                card_names = choices_with_names(service.names(), "武将")
                tables = (service.table("skill"), service.skill_names(), service.table("skillMessage.json"),
                          [service.table(f"skillRefreshG{threshold}") for threshold in THRESHOLDS])
                skill_tables = tables
                names = card_names
                card_labels = {code: title for title, code in names.items()}
                filter_cards()
            pid = current_id()
            if not pid:
                summary.set("请先在本地客户端登录并选择角色。")
                return
            player, record = backend.view(pid, service.namespace)
            count = len(player.get(service.inventory, {}))
            active = bool(record.get("active"))
            ready = bool(names)
            if active:
                card = record[service.receipt]
                title = card_labels.get(card["baseId"], card["baseId"])
                summary.set(f"已生成 {title} · G{card['grade']} Lv.{card['level']} · 武将栏 {count} 张")
            else:
                summary.set(f"武将栏 {count} 张")
        except Exception as exc:
            summary.set(friendly_error(exc))
        finally:
            editing = ready and not active
            for widget in editable:
                widget.state(["!disabled"] if editing else ["disabled"])
            for widget in (card_choice_box, grade, *(slot[1] for slot in slots)):
                widget.configure(state="readonly" if editing else "disabled")
            for button in (reset, create):
                button.state(["!disabled"] if editing else ["disabled"])
            for button in (recall, keep):
                button.state(["!disabled"] if active else ["disabled"])

    def grant():
        try:
            pid = current_id()
            base = names.get(card_choice_box.get())
            if not pid or not base:
                raise ValueError("请先选择当前角色与要生成的武将。")
            status = {"grade": current_grade(), "level": level_text.get()}
            for key, (basic, added, _) in attributes.items():
                try:
                    status[key], status[key + "Add"] = attribute_values(basic.get(), added.get())
                except ValueError as exc:
                    raise ValueError("基础值和追加值须为有效的非负整数。") from exc
            skills = {}
            for index, (_, selector, _, _, special) in enumerate(slots):
                choice = selected_options[index].get(selector.get())
                if choice:
                    skills[str(index + 1)] = {"id": choice.code, "learning": 1 if special.get() else THRESHOLDS[index]}
            request = {"baseId": base, "status": status, "skills": skills}
            preview = backend.local_request(service.api, pid, {**request, "preview": True})["preview"]
            text = preview_text(preview, card_choice_box.get(), skill_tables[1])
            if messagebox.askokcancel("确认生成测试武将", text, default="cancel", parent=parent):
                if pid != current_id():
                    raise ValueError("当前角色已切换，请重新预览。")
                backend.local_request(service.api, pid, {**request, "versions": preview["versions"]})
                notice.set("已生成。请重新打开原客户端编成查看。")
                refresh()
        except Exception as exc:
            notice.set(friendly_error(exc))

    def finish(remove):
        try:
            backend.check_server()
            service.finish(current_id(), remove=remove)
            notice.set("已撤回，请重新打开原客户端编成。" if remove else "已保留本张并结束测试。")
            refresh()
        except Exception as exc:
            notice.set(friendly_error(exc))

    card_query.trace_add("write", filter_cards)
    card_choice_box.bind("<<ComboboxSelected>>", reset_fields)
    grade.bind("<<ComboboxSelected>>", change_grade)
    level_text.trace_add("write", update_level)
    for basic, added, _ in attributes.values():
        for field in (basic, added):
            field.trace_add("write", update_totals)
    reset.configure(command=reset_fields)
    expand.configure(command=edit_advanced)
    create.configure(command=grant)
    recall.configure(command=lambda: finish(True))
    keep.configure(command=lambda: finish(False))
    return refresh, prefill


def preview_text(preview: dict, title: str, skill_names: dict) -> str:
    card = preview["character"]
    lines = [f"{title} · {card['baseId']}", f"G{card['grade']} · Lv.{card['level']} · 经验 {card['exp']}"]
    for field, name in zip(ATTRIBUTES, ATTRIBUTE_NAMES):
        total, added = card[field], card[field + "Add"]
        lines.append(f"{name}  {total - added} + {added} = {total}")
    for index, threshold in enumerate(THRESHOLDS):
        skill = card["skills"][str(index)]
        code = skill["id"]
        detail = EMPTY
        if code != "empty":
            learn = skill["learning"]
            detail = f"{simplified(skill_names.get(code, code))}（{code}） · G{learn} · {awakening_status(card['grade'], learn)}"
        lines.append(f"G{threshold} 槽  {detail}")
    lines.append(f"武将栏  {preview['count']} → {preview['count'] + 1} / {preview['limit']}")
    return "\n".join(lines)
