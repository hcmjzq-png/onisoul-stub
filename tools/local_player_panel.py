"""Player-facing home page for the existing Windows debug tool."""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
import os
from time import monotonic
from unicodedata import normalize


@lru_cache(maxsize=16384)
def simplified(name: str) -> str:
    if os.name != "nt" or not name:
        return name
    import ctypes

    # Pass -1 so Windows measures UTF-16 code units and includes the terminator.
    convert = ctypes.windll.kernel32.LCMapStringEx
    args = ("zh-CN", 0x02000000, name, -1)  # LCMAP_SIMPLIFIED_CHINESE
    size = convert(*args, None, 0, None, None, 0)
    if size:
        buffer = ctypes.create_unicode_buffer(size)
        if convert(*args, buffer, size, None, None, 0):
            return buffer.value
    return name


def search_key(value: str) -> str:
    return simplified(normalize("NFKC", value)).casefold().strip()


def named_results(names: dict[str, str], term: str, *, limit: int = 120, browse: bool = False) -> dict[str, str]:
    query = search_key(term)
    if not query and not browse:
        return {}
    candidates = []
    for code, name in names.items():
        if not name or name == code:
            continue
        key = search_key(name)
        if query in key:
            candidates.append((key != query, not key.startswith(query), key, code, simplified(name)))
    total = Counter(row[4] for row in candidates)
    counts: Counter[str] = Counter()
    results = {}
    for _, _, _, code, label in sorted(candidates)[:limit]:
        counts[label] += 1
        display = f"{label}（同名第 {counts[label]} 项）" if total[label] > 1 else label
        results[display] = code
    return results


def choices_with_names(names: dict[str, str], group: str) -> dict[str, str]:
    choices = named_results(names, "", browse=True, limit=len(names))
    unnamed = sorted(code for code, name in names.items() if not name or name == code)
    choices.update({f"未命名{group} {number}": code for number, code in enumerate(unnamed, 1)})
    return choices


@lru_cache(maxsize=1)
def sourced_skills() -> dict[tuple[str, int], dict[str, str]]:
    from app.business.character_unique_skills import SLOT_NAMES, approvals, load_config

    config = load_config()
    grades = {slot: grade for grade, slot in SLOT_NAMES.items()}
    scopes = config["catalog_sync"]["scopes"]
    result: dict[tuple[str, int], dict[str, str]] = {}
    for (channel, reference, card, slot), rule in approvals(config).items():
        scope = scopes.get(reference)
        source = f"{scope['scope']}（{scope['date']}）" if scope else f"{channel} / {reference}"
        for entry in rule["pool"]:
            result.setdefault((card, grades[slot]), {}).setdefault(entry["skill_id"], f"固有技 · {source}")
    for card, material in config["catalog_sync"].get("inheritance_materials", {}).items():
        for code, slots in material["candidates"].items():
            for slot in slots:
                result.setdefault((card, grades[slot]), {}).setdefault(code, f"继承材料 · {material['item_id']}")
    return result


@lru_cache(maxsize=1)
def skill_cards() -> dict[str, dict[str, int]]:
    mapping: dict[str, dict[str, int]] = {}
    for (card, grade), candidates in sourced_skills().items():
        for code in candidates:
            cards = mapping.setdefault(code, {})
            cards[card] = min(grade, cards.get(card, grade))
    return mapping


def card_choice(service, base: str, skill: str | None) -> dict:
    options = {"baseId": base, "status": {}, "skills": {}}
    if not skill:
        return options
    grade = skill_cards().get(skill, {}).get(base, 2)
    slot_index = grade // 2
    options["status"] = {"grade": grade}
    options["skills"] = {str(slot_index): {"id": skill, "learning": grade}}
    service.blueprint(base, options["status"], options["skills"])
    return options


def skill_targets(names: dict[str, str], skill: str | None) -> tuple[dict[str, str], bool]:
    if not skill:
        return {}, False
    related = {base: names[base] for base in skill_cards().get(skill, {}) if base in names}
    if related:
        return named_results(related, "", browse=True), True
    # Offer a known eligible card for a standalone combat test when there is
    # no recorded ownership. The card picker can still choose a different one.
    fallback = "chara1_00001_01"
    if fallback not in names:
        fallback = next((code for code, name in names.items() if name and name != code), "")
    return named_results({fallback: names[fallback]} if fallback else {}, "", browse=True), False


def friendly_error(error: Exception) -> str:
    message = str(error)
    if "stub has no assets" in message:
        return "本地游戏缺少这项操作需要的资料。请先检查本地资源。"
    if isinstance(error, ValueError) and any("\u3400" <= ch <= "\u9fff" for ch in message):
        return message
    return "暂时无法完成。请确认本地游戏已进入主城、本地测试服在线，再试一次。"


def home_panel(root, backend, current_id, open_story, open_character):
    import tkinter as tk
    from tkinter import messagebox, ttk

    from app.business.local_compat.local_player_tools import API

    frame = ttk.Frame(root, padding=(18, 12))
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="常用一键快捷区", font=("Microsoft YaHei UI", 18, "bold")).pack(anchor="w")
    status, note = tk.StringVar(), tk.StringVar(value="先在本地游戏进入主城，再选要测试的角色。")
    ttk.Label(frame, textvariable=status).pack(anchor="w", pady=(4, 2))
    ttk.Label(frame, text="主城按 F8 打开工具 · F9 卡包单抽 · F7 每日任务 · F11 巨恶报名 · Shift + F9 聊天").pack(anchor="w", pady=(0, 8))
    controls = []
    buttons = ttk.Frame(frame)
    buttons.pack(fill="x")
    for col in range(3):
        buttons.columnconfigure(col, weight=1, uniform="quick")

    def run(action, confirm=None):
        pid = current_id()
        if not pid:
            note.set("请先在本地游戏登录、进入主城，再刷新并选择角色。")
            return
        if confirm and not messagebox.askyesno("请确认", confirm, icon="warning", default="no", parent=root):
            return
        try:
            result = backend.local_request(API, pid, {"action": action, "confirmed": bool(confirm)})
            note.set(result["message"])
        except Exception as exc:
            note.set(friendly_error(exc))
        refresh()

    groups = (
        ("一键补给", "资源、七色魂和三种行动点补满；测试小判至少补到一万。",
         (("立即补给", "refill", None),)),
        ("经典卡包 · 天下布武‧壹", "开启后回主城按 F9 单抽，花的是测试小判。",
         (("开启经典卡包", "classicOpen", None), ("关闭经典卡包", "classicClose", None))),
        ("恶鬼罗刹", "备好恶鬼和出战点数。回主城重开恶鬼罗刹。",
         (("准备恶鬼", "raidOpen", None), ("重开恶鬼", "raidRestart", "重开会撤回本轮战果和奖励。确定重开吗？"))),
        ("巨恶 · 大合战", "开启半小时测试场。回主城按 F11 报名。",
         (("开启巨恶", "giantOpen", None), ("重开巨恶", "giantRestart", "会清除本场的报名、阶段和连锁。确定重开吗？"))),
        ("物语与任务", "开放巡检前两话后，从主城重新打开物语。",
         (("开放巡检", "storyOpen", None), ("清空巡检进度", "storyReset", "会清除巡检进度和临时解锁。确定清空吗？"))),
    )
    for index, (title, help_text, actions) in enumerate(groups):
        row, col = divmod(index, 3)
        section = ttk.LabelFrame(buttons, text=title, padding=(10, 6))
        section.grid(row=row, column=col, sticky="nsew", padx=4, pady=4)
        ttk.Label(section, text=help_text, wraplength=245).pack(anchor="w", pady=(0, 4))
        line = ttk.Frame(section)
        line.pack(anchor="w")
        for label, action, confirm in actions:
            button = ttk.Button(line, text=label, command=lambda a=action, c=confirm: run(a, c))
            button.pack(side="left", padx=(0, 3))
            controls.append(button)
        if index == 4:
            ttk.Button(section, text="选关与进度", command=open_story).pack(anchor="w", pady=(4, 0))

    cards = ttk.LabelFrame(frame, text="武将生成快捷入口", padding=(10, 6))
    cards.pack(fill="x", pady=(5, 3))
    ttk.Label(cards, text="可先按中文名称搜索武将或技能，再进入三槽配置与预览。",
              wraplength=710).pack(anchor="w")
    names: tuple[dict, dict] = ({}, {})
    options = [{}, {}]
    terms, selectors = [], []

    def select_related(_event=None):
        if terms[0].get().strip():
            return
        skill = options[1].get(selectors[1].get())
        options[0], matched = skill_targets(names[0], skill)
        selectors[0].configure(values=list(options[0]))
        selectors[0].set(next(iter(options[0]), ""))
        if options[0] and matched:
            note.set("已找到有来源记录的武将。打开生成可核对技能槽和来源。")
        elif options[0]:
            note.set(f"已选「{selectors[0].get()}」试用这个技能。要换人，可以再搜武将。")

    def search(index):
        nonlocal names
        try:
            if not names[0]:
                names = backend.characters.names(), backend.characters.skill_names()
            options[index] = named_results(names[index], terms[index].get())
            selector = selectors[index]
            selector.configure(values=list(options[index]))
            selector.set(next(iter(options[index]), ""))
            if index == 1:
                select_related()
            if not options[index] and terms[index].get().strip():
                note.set("没有找到这个名字，试试少输入几个字。")
        except Exception as exc:
            note.set(friendly_error(exc))

    for index, title in enumerate(("武将名", "技能名（可选）")):
        line = ttk.Frame(cards)
        line.pack(fill="x", pady=(3, 0))
        ttk.Label(line, text=title, width=15).pack(side="left")
        term = tk.StringVar()
        terms.append(term)
        entry = ttk.Entry(line, width=20, textvariable=term)
        entry.pack(side="left", padx=(0, 5))
        entry.bind("<Return>", lambda _e, i=index: search(i))
        ttk.Button(line, text="查找", command=lambda i=index: search(i)).pack(side="left", padx=(0, 5))
        selector = ttk.Combobox(line, state="readonly", width=30)
        selector.pack(side="left", fill="x", expand=True)
        selectors.append(selector)
        if index == 1:
            selector.bind("<<ComboboxSelected>>", select_related)
        term.trace_add("write", lambda *_args, i=index: selectors[i].set(""))

    def configure():
        base = options[0].get(selectors[0].get())
        skill = options[1].get(selectors[1].get())
        if (terms[0].get().strip() and not base) or (terms[1].get().strip() and not skill):
            note.set("请从搜索结果中选中武将或技能。")
            return
        pid = current_id()
        if not pid:
            note.set("请先选择当前已登录的本地角色。")
            return
        try:
            open_character(base, skill)
        except Exception as exc:
            note.set(friendly_error(exc))

    def finish(remove):
        try:
            backend.check_server()
            backend.characters.finish(current_id(), remove=remove)
            note.set("已撤回上一张测试卡，请重新打开编成。" if remove else "已把这张卡留在仓库，可以继续发下一张。")
        except Exception as exc:
            note.set(friendly_error(exc))

    line = ttk.Frame(cards)
    line.pack(anchor="w", pady=(4, 0))
    for label, command in (("打开武将生成", configure), ("保留上一张", lambda: finish(False)), ("撤回上一张", lambda: finish(True))):
        button = ttk.Button(line, text=label, command=command)
        button.pack(side="left", padx=(0, 6))
        controls.append(button)
    ttk.Label(frame, textvariable=note, wraplength=750, foreground="#704500").pack(anchor="w", pady=(5, 0))
    checked = -10.0
    online = False

    def refresh():
        nonlocal checked, online
        now = monotonic()
        if now - checked >= 5:
            try:
                backend.check_server()
                online = True
            except Exception:
                online = False
            checked = now
        pid = current_id()
        caption = "本地测试服在线" if online else "本地测试服暂未连接：检查本地游戏，再重试。"
        if online and not pid:
            caption += " · 进入主城后点上方「刷新角色」"
        status.set(caption)
        for button in controls:
            button.state(["!disabled"] if online and pid else ["disabled"])

    return refresh
