"""Guided checks over the same local scenarios and ordinary PC routes."""
from __future__ import annotations

from collections import Counter
import tkinter as tk
from tkinter import ttk

if __package__:
    from .local_client_evidence import ClientEvidence, lottery_evidence, withdrawal_evidence
else:
    from local_client_evidence import ClientEvidence, lottery_evidence, withdrawal_evidence

INK = "#eaf0f7"
MUTED = "#a8bdcf"
GREEN = "#8aebbf"
AMBER = "#ffcb8d"
BASE = "#111b28"
SURFACE = "#1b2939"
FONT = "Microsoft YaHei UI"


def label(parent, value, *, size=10, color=INK, background=BASE):
    options = {"textvariable": value} if isinstance(value, tk.Variable) else {"text": value}
    return tk.Label(parent, **options, bg=background, fg=color, justify="left", anchor="w",
                    font=(FONT, size))


class RunPanel:
    """Shared layout for the current action, observed changes and evidence."""

    def __init__(self, root, rows, headings):
        self.frame = tk.Frame(root, background=BASE, padx=18, pady=12)
        self.frame.pack(fill="both", expand=True)
        self.status, self.next, self.details, self.feedback = (tk.StringVar() for _ in range(4))
        self.inputs = tk.Frame(self.frame, background=BASE)
        self.inputs.pack(fill="x", pady=(0, 9))
        label(self.frame, self.status, size=14, color=GREEN).pack(fill="x", pady=(0, 3))
        label(self.frame, self.next, color=MUTED).pack(fill="x", pady=(0, 11))
        table = tk.Frame(self.frame, background=SURFACE, padx=10, pady=6)
        table.pack(fill="x")
        self.cells = []
        for col, title in enumerate(headings):
            table.columnconfigure(col, weight=1)
            label(table, title, color=MUTED, background=SURFACE).grid(row=0, column=col, sticky="ew", pady=3)
        for row, title in enumerate(rows, 1):
            label(table, title, background=SURFACE).grid(row=row, column=0, sticky="ew", pady=5)
            values = [tk.StringVar(value="—") for _ in headings[1:]]
            self.cells.append(values)
            for col, value in enumerate(values, 1):
                label(table, value, background=SURFACE).grid(row=row, column=col, sticky="ew", pady=5)
        self.controls = tk.Frame(self.frame, background=BASE)
        self.controls.pack(fill="x", pady=(11, 4))
        label(self.frame, self.feedback, color=AMBER).pack(fill="x")

    def show(self, status, step, rows):
        self.status.set(status)
        self.next.set(step)
        for cells, values in zip(self.cells, rows):
            for cell, value in zip(cells, values):
                cell.set(value)

    def buttons(self, actions):
        buttons = []
        for title, command in actions:
            button = ttk.Button(self.controls, text=title, command=command)
            button.pack(side="left", padx=(0, 8))
            buttons.append(button)
        return buttons


def set_buttons(buttons, available):
    for button, enabled in zip(buttons, available):
        button.state(["!disabled"] if enabled else ["disabled"])


def lotus_panel(root, backend, current_id):
    service = backend.lottery
    pools = service.pools()
    pool_ids = tuple(pools)
    panel = RunPanel(root, ("魂余额", "本轮到账武将"), ("检查项", "准备前", "抽卡前", "现在"))
    pool_box = ttk.Combobox(panel.inputs, state="readonly", width=15,
                            values=[f"{pool['name']}鬼签" for pool in pools.values()])
    pool_box.pack(side="left", padx=(0, 8))
    if pools:
        pool_box.current(0)
    count = ttk.Combobox(panel.inputs, state="readonly", width=5, values=service.draw_counts())
    count.pack(side="left")
    count.current(0)
    label(panel.inputs, "抽").pack(side="left", padx=6)
    price = tk.StringVar()
    label(panel.inputs, price, color=MUTED).pack(side="right")

    result_area = tk.Frame(panel.frame, background=BASE)
    result_area.pack(fill="both", expand=True, pady=(4, 0))
    label(result_area, panel.details, color=MUTED).pack(fill="x", pady=(0, 5))
    cards = ttk.Treeview(result_area, show="headings", columns=("name", "rarity", "count"), height=3)
    for key, name, width in (("name", "抽到的武将", 270), ("rarity", "稀有度", 75), ("count", "数量", 65)):
        cards.heading(key, text=name, anchor="w")
        cards.column(key, width=width, stretch=key == "name", anchor="w")
    scroll = ttk.Scrollbar(result_area, orient="vertical", command=cards.yview)
    scroll.pack(side="right", fill="y")
    cards.configure(yscrollcommand=scroll.set)
    cards.pack(side="left", fill="both", expand=True)

    evidence = ClientEvidence(backend.gateway_logs)
    evidence.mark()
    captures = []
    selected = None
    verified = None
    displayed = None

    def refresh(_event=None):
        nonlocal selected, verified, displayed
        pid = current_id()
        if pid != selected:
            selected, verified = pid, None
            captures.clear()
            panel.feedback.set("")
        active, receipt, ready = False, None, False
        try:
            if not pid or not pool_ids:
                panel.show("等待选择角色" if not pid else "没有开放的卡池",
                           "先在原 PC 登录，再刷新角色。" if not pid else "",
                           [("—", "—", "—")] * 2)
                panel.details.set("")
                return
            player, record = backend.view(pid, backend.lottery_namespace)
            active = bool(record.get("active"))
            ready = True
            if active and record["pool"] in pool_ids:
                pool_box.current(pool_ids.index(record["pool"]))
                count.set(record["count"])
            pool = pools[pool_ids[pool_box.current()]]
            current = player.get("souls", {}).get(pool["color"], 0)
            quantity = int(count.get())
            cost = pool["price"] * quantity
            price.set(f"应扣 {cost:,} {pool['name']}")
            if not active:
                panel.show("待准备", "选好卡池和抽数后，点「准备这轮」。",
                           [("—", "—", f"{current:,}"), ("—", "—", "—")])
                panel.details.set(f"武将栏当前 {len(player['characters']):,} 张")
                return

            receipt = record.get("receipt")
            original, prepared = record["original"] or 0, record["prepared"]
            captures.extend(reply for reply in evidence.read() if reply.api == "politic/lottery/lot")
            del captures[:-16]
            if receipt:
                settlement = receipt["response"]["id"]
                if lottery_evidence(captures, receipt):
                    verified = settlement
                grants = receipt["grants"]
                received = sum(player["characters"].get(key) == card for key, card in grants.items())
                spent = receipt["before"] - receipt["after"]
                correct = (received == quantity and spent == cost
                           and receipt["before"] == prepared and current == receipt["after"])
                panel.show("扣费与发卡已核对" if correct else "实际状态与本轮结算有差异",
                           "返回游戏城下町后，可恢复抽前重跑，或还原并结束。" if correct else "查看当前余额与到账数量。",
                           [(f"{original:,}", f"{receipt['before']:,}", f"{current:,}"),
                            ("—", "0 张", f"{received:,} 张")])
                trace = "已收到原客户端结算" if verified == settlement else "已读到保存的结算"
                panel.details.set(f"{trace} · 扣 {spent:,} {pool['name']} · 发 {len(grants)} 张")
            else:
                panel.show("等待原客户端抽卡", f"城下町 → 鬼签 → {pool['name']}鬼签 → 抽 {quantity} 次鬼签",
                           [(f"{original:,}", f"{prepared:,}", f"{current:,}"), ("—", "0 张", "0 张")])
                failure = captures[-1] if captures and not captures[-1].ok else None
                if failure and backend.only_session_player(pid):
                    panel.status.set("原客户端抽卡请求未完成")
                    panel.details.set(failure.body.get("errorReason") or f"客户端抽卡请求失败（HTTP {failure.status}）。")
                else:
                    panel.details.set("抽完后在这里核对扣费和发卡。")
        except Exception as exc:
            panel.status.set("当前状态需要检查")
            panel.feedback.set(str(exc))
        finally:
            for box in pool_box, count:
                box.configure(state="disabled" if active else "readonly")
            set_buttons(buttons, (ready and not active, bool(receipt), active))
            rows = tuple(Counter((item["name"], item["rarity"]) for item in (receipt or {}).get("items", ())).items())
            if rows != displayed:
                cards.delete(*cards.get_children())
                for (name, rarity), amounts in rows:
                    cards.insert("", "end", values=(name, rarity, amounts))
                displayed = rows

    def change(mode):
        nonlocal verified
        try:
            backend.check_server()
            pid = current_id()
            if mode == "prepare":
                service.prepare(pid, pool_ids[pool_box.current()], int(count.get()))
                panel.feedback.set("")
            else:
                service.restore(pid, original=mode == "original")
                panel.feedback.set("已还原到准备前。" if mode == "original" else "已恢复抽前，可重跑同一笔。")
            verified = None
            captures.clear()
            evidence.mark()
        except Exception as exc:
            panel.feedback.set(str(exc))
        refresh()

    buttons = panel.buttons((("准备这轮", lambda: change("prepare")), ("恢复抽前重跑", lambda: change("retry")),
                             ("还原并结束", lambda: change("original"))))
    pool_box.bind("<<ComboboxSelected>>", refresh)
    count.bind("<<ComboboxSelected>>", refresh)
    return refresh


def turf_check_panel(root, backend, current_id):
    from app.business.local_compat.local_turf_campaign import WITHDRAW
    from app.business.war_campaigns_commands import enroll_turf_war
    from app.business.war_campaigns_events import replay_turf_roster, turf_war_phase

    campaign = backend.turf_campaign
    panel = RunPanel(root, ("报名阵营", "所选战场", "城下町活动入口"), ("检查项", "退场前", "现在"))
    panel.inputs.pack_forget()
    label(panel.frame, panel.details, color=MUTED).pack(fill="x", pady=(8, 0))
    evidence = ClientEvidence(backend.gateway_logs)
    pending = None
    undo = None
    watching = None
    replies = []
    selection = None

    def field_name(event, member):
        field = member["battlefield"]
        fields = list(event["plan"]["battlefields"].values())
        return f"战场 {fields.index(field) + 1}" if field in fields else "未选场"

    def refresh():
        nonlocal undo, selection, watching
        pid = current_id()
        if pid != selection:
            selection, watching = pid, None
            panel.feedback.set("")
        undo = None
        opened, member, withdrawn = False, None, None
        try:
            event = campaign.active() if pid else None
            roster = replay_turf_roster(event) if event else None
            phase = turf_war_phase(event, campaign.clock(), roster=roster) if event else "closed"
            opened = phase != "closed"
            if not pid or not opened:
                panel.show("等待选择角色" if not pid else "待准备",
                           "先在原 PC 登录，再刷新角色。" if not pid else "点「准备退场测试」，自动报名并选战场 1。",
                           [("—", "—")] * 3)
                panel.details.set("")
                return
            marker = (event["plan"]["eventId"], pid)
            member, withdrawn = roster.members.get(pid), roster.withdrawn.get(pid)
            before = withdrawn["member"] if withdrawn else member
            team = {"east": "东军", "west": "西军"}[before["team"]] if before else "—"
            field = field_name(event, before) if before else "—"
            if withdrawn:
                undo = (*marker, withdrawn["seq"])
                attributable = backend.only_session_player(pid)
                if watching != undo:
                    if attributable:
                        watching = undo
                        evidence.mark()
                        replies.clear()
                observed, retried = False, False
                if watching == undo:
                    if attributable:
                        replies.extend(reply for reply in evidence.read() if reply.api != "politic/lottery/lot")
                        observed = withdrawal_evidence(replies)
                        retried = any(reply.api == "turfWar/entryWar" for reply in replies)
                    else:
                        watching = None
                status = "原客户端退场已核对" if observed else "已退场"
                if attributable and not observed:
                    status += " · 等待原客户端刷新"
                panel.show(status,
                           "可以恢复原报名，或结束测试。" if observed else "原 PC 从编成返回城下町，确认活动图标消失。",
                           [(team, "未报名"), (field, "无"), ("应显示", "已隐藏" if observed else "等待核对")])
                if observed:
                    panel.details.set("已观察到城下町刷新，且没有重新报名。")
                elif retried:
                    panel.status.set("客户端再次发出了报名请求")
                    panel.details.set("普通战况仍显示未报名。")
                elif attributable:
                    panel.details.set("存档已更新。原客户端刷新结果将在这里显示。")
                else:
                    panel.details.set("存档已更新。当前会话无法单独归属，请在原 PC 查看刷新结果。")
            elif member:
                panel.show("退场条件已准备", "原 PC 从编成回城可看到活动图标，然后点「退出本场」。",
                           [(team, team), (field, field), ("应显示", "待核对")])
                panel.details.set("在城下町核对入口即可，活动地图的首次参战脚本仍缺失。")
            else:
                panel.show("正在准备" if pending else "场次开放 · 角色未报名",
                           "等候准备完成。" if pending else "点「准备退场测试」，填写当前角色的报名和战场。",
                           [("—", "—"), ("—", "—"), ("—", "显示" if phase == "open" else "待开放")])
                panel.details.set("")
        except Exception as exc:
            panel.status.set("当前状态需要检查")
            panel.feedback.set(str(exc))
        finally:
            selected_field = member and member["battlefield"] != "none"
            set_buttons(buttons, (pid and not pending and not selected_field and not withdrawn,
                                  bool(member) and not pending, bool(undo), opened and not pending))

    def fill_preparation():
        nonlocal pending
        event_id, pid = pending
        try:
            actual = campaign.active()
            if not actual or actual["plan"]["eventId"] != event_id or pid != current_id():
                raise ValueError("角色或测试场已切换，请重新准备。")
            phase = turf_war_phase(actual, campaign.clock())
            if phase == "scheduled":
                root.after(300, fill_preparation)
                return
            if phase != "open":
                raise ValueError("此测试场已结束。")
            with campaign.atomic_event(event_id, pid) as draft:
                event, player = draft["event"], draft["player"]
                now = campaign.clock()
                enroll_turf_war(event, player, pid, now=now)
                member = replay_turf_roster(event).members.get(pid)
                if not member or member["battlefield"] == "none":
                    enroll_turf_war(event, player, pid, now=now, battlefield=event["plan"]["battlefields"]["battlefield01"])
            panel.feedback.set("")
        except Exception as exc:
            panel.feedback.set(str(exc))
        pending = None
        refresh()

    def prepare():
        nonlocal pending, watching
        try:
            backend.check_server()
            current = campaign.active()
            if not current or turf_war_phase(current, campaign.clock()) == "closed":
                current = campaign.start()
            watching = None
            pending = (current["plan"]["eventId"], current_id())
            fill_preparation()
        except Exception as exc:
            panel.feedback.set(str(exc))
        refresh()

    def withdraw():
        nonlocal watching
        try:
            pid = current_id()
            backend.local_request(WITHDRAW, pid, {})
            current = campaign.active()
            receipt = replay_turf_roster(current).withdrawn[pid]
            watching = (current["plan"]["eventId"], pid, receipt["seq"])
            replies.clear()
            evidence.mark()
            panel.feedback.set("")
        except Exception as exc:
            panel.feedback.set(str(exc))
        refresh()

    def finish(restore):
        nonlocal watching
        try:
            backend.check_server()
            if restore:
                campaign.restore_withdrawal(*undo)
                panel.feedback.set("已恢复原阵营和战场。")
            else:
                campaign.stop(campaign.active()["plan"]["eventId"])
                panel.feedback.set("测试场已结束。")
            watching = None
        except Exception as exc:
            panel.feedback.set(str(exc))
        refresh()

    buttons = panel.buttons((("准备退场测试", prepare), ("退出本场", withdraw),
                             ("恢复报名", lambda: finish(True)), ("结束测试场", lambda: finish(False))))
    return refresh


def workbench(root, backend, current_id):
    note = ttk.Notebook(root)
    note.pack(fill="both", expand=True)
    lottery, turf = ttk.Frame(note), ttk.Frame(note)
    note.add(lottery, text="抽卡扣费与发卡")
    note.add(turf, text="合战退场")
    panels = (lotus_panel(lottery, backend, current_id), turf_check_panel(turf, backend, current_id))

    def refresh(_event=None):
        current = note.select()
        if current:
            panels[note.index(current)]()

    note.bind("<<NotebookTabChanged>>", refresh)
    return refresh
