"""PC-facing controls for reversible save changes and the remaining debug routes."""
from __future__ import annotations

from datetime import datetime
import tkinter as tk
from tkinter import messagebox, ttk


def state_panel(root, backend, current_id):
    from app.business.local_compat import local_state_debug as routes

    actions = {
        "城下町 · 增加建筑经验": (routes.ADD_EXP, "为未满级建筑增加经验。实际升级仍在客户端完成。"),
        "城下町 · 仓库建筑升阶": (routes.GRADE, "让仓库里有明确后继且空闲的建筑升一阶。"),
        "城下町 · 清理空闲建筑": (routes.CLEAR, "清理主城空闲建筑，保留城池与运行中的建筑。"),
        "领主 · 提升等级": (routes.LEVEL, "补足下一等级的经验，按现有任务限制和容量规则升级。执行或回退后，在原客户端页头右键 Reload 刷新等级缓存。"),
        "编成 · 清理未使用武将": (routes.DELETE_CHARACTERS, "保留头像、编队中的武将以及锁定武将。"),
        "编成 · 清理未使用装备": (routes.DELETE_EQUIPS, "保留编队中使用的装备以及锁定装备。"),
        "物语 · 重置巡检": (routes.RESET_QUEST, "清除本地巡检进度和临时解锁。"),
        "物语 · 标记巡检通关": (routes.COMPLETE_QUEST, "标记领内巡检前两章通关，无通关奖励。"),
        "物语 · 生成巡检首领": (routes.ENCOUNTER, "选择一处巡检首领，回客户端从物语页面进入战斗。"),
        "好友 · 处理收到的申请": (routes.FRIEND, "选择当前角色收到的申请。两个角色的好友记录一起更新。"),
        "收藏 · 添加系列藏品": (routes.COLLECTION, "为所选系列的每种藏品增加指定数量，可在客户端查看收藏。"),
        "领主 · 清除移籍冷却": (routes.CLEAR_MIGRATION, "清除正常移籍保存的冷却时间；回客户端重新打开领主的移籍页读取。"),
        "军师 · 租用将过期": (routes.NAVIGATOR_NEAR, "把当前有效租约改为60秒后到期。到期后重新进入城下町，确认自动切回和提示，再回退本次。"),
        "付费卡包 · 重置购买阶次": (routes.RESET_CREDIT_STEP, "清零正常购买累积的阶次。回客户端F9兼容面板刷新价格；可回退本次。"),
    }
    blockers = (
        ("登录 · 调试登录 / 开发登录", "服务端已有独立密钥控制，当前工具使用正常客户端登录。"),
    )

    note = ttk.Notebook(root)
    note.pack(fill="both", expand=True, padx=10, pady=8)
    main, coverage, campaign, claims, leases, paid, national, gigantic, cog, reset = (ttk.Frame(note, padding=12) for _ in range(10))
    note.add(main, text="操作与回退")
    note.add(campaign, text="合战状态")
    note.add(claims, text="收藏领奖回退")
    note.add(leases, text="军师租约")
    note.add(paid, text="卡包价格")
    note.add(national, text="国力供纳")
    note.add(gigantic, text="大合战")
    note.add(cog, text="本地登录测试")
    note.add(reset, text="角色重置")
    note.add(coverage, text="其余接口状态")
    refresh_campaign = turf_panel(campaign, backend, current_id)
    refresh_claims = collection_reward_panel(claims, backend, current_id)
    refresh_leases = navigator_panel(leases, backend, current_id)
    refresh_paid = paid_pack_panel(paid, backend, current_id)
    refresh_national = national_power_panel(national, backend, current_id)
    refresh_gigantic = gigantic_panel(gigantic, backend, current_id)
    refresh_cog = cog_panel(cog, backend, current_id)
    refresh_reset = player_reset_panel(reset, backend, current_id)
    text = tk.Text(coverage, wrap="word", width=48, height=13, padx=8, pady=8,
                   font=("Microsoft YaHei UI", 10), relief="flat")
    scrollbar = ttk.Scrollbar(coverage, command=text.yview)
    text.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right", fill="y")
    text.pack(fill="both", expand=True)
    for label, reason in blockers:
        text.insert("end", f"{label}\n{reason}\n\n")
    text.configure(state="disabled")

    choice = ttk.Combobox(main, state="readonly", values=list(actions))
    choice.current(0)
    choice.pack(fill="x")
    description, status, feedback = tk.StringVar(), tk.StringVar(), tk.StringVar()
    ttk.Label(main, textvariable=description, wraplength=490).pack(anchor="w", pady=(10, 8))
    fields = ttk.Frame(main)
    fields.pack(fill="x")
    field_label = ttk.Label(fields)
    amount = ttk.Spinbox(fields, from_=1, to=2147483647, width=14)
    amount.set("2147483647")
    detail = ttk.Combobox(fields, state="readonly", width=24)
    reply = ttk.Combobox(fields, values=["同意", "拒绝"], state="readonly", width=6)
    reply.current(0)
    collection = ttk.Combobox(fields, values=["宝玉", "名物"], state="readonly", width=5)
    collection.current(0)
    quantity = ttk.Spinbox(fields, from_=1, to=1000, width=6)
    quantity.set("1")
    bar = ttk.Frame(main)
    bar.pack(fill="x", pady=12)
    ttk.Separator(main).pack(fill="x")
    ttk.Label(main, textvariable=status, wraplength=490).pack(anchor="w", pady=(10, 4))
    ttk.Label(main, textvariable=feedback, wraplength=490, foreground="#8a4a00").pack(anchor="w")
    targets = []
    series_ids = []

    def refresh(_event=None):
        if note.select() == str(national):
            refresh_national()
        if note.select() == str(gigantic):
            refresh_gigantic()
        if note.select() == str(cog):
            refresh_cog()
        if note.select() == str(reset):
            refresh_reset()
            return
        if note.select() == str(paid):
            refresh_paid()
            return
        if note.select() == str(leases):
            refresh_leases()
            return
        if note.select() == str(claims):
            refresh_claims()
            return
        if note.select() == str(campaign):
            refresh_campaign()
            return
        if note.select() != str(main):
            return
        api, desc = actions[choice.get()]
        description.set(desc)
        selected_detail = detail.get()
        for widget in (field_label, amount, detail, reply, collection, quantity):
            widget.pack_forget()
        run.configure(state="disabled")
        restore.configure(state="disabled")
        keep.configure(state="disabled")
        pid = current_id()
        if not pid:
            status.set("先登录客户端，再选择角色。")
            return
        try:
            player, record = backend.view(pid, backend.state_namespace)
            active = record.get("active")
            if api in {routes.ADD_EXP, routes.ENCOUNTER, routes.FRIEND, routes.COLLECTION}:
                field_label.configure(text={routes.ADD_EXP: "增加经验", routes.ENCOUNTER: "巡检位置",
                                            routes.FRIEND: "申请人", routes.COLLECTION: "类型 / 系列 / 每种件数"}[api])
                field_label.pack(side="left", padx=(0, 8))
            if api == routes.ADD_EXP:
                amount.pack(side="left")
            elif api == routes.ENCOUNTER:
                values = [f"第 {(n - 1) // 10 + 1} 章 · 第 {(n - 1) % 10 + 1} 区" for n in range(1, 21)]
                detail.configure(values=values)
                detail.set(selected_detail if selected_detail in values else values[0])
                detail.pack(side="left")
            elif api == routes.FRIEND:
                targets[:] = [target for target, offer in player.get("socialOffers", {}).items()
                              if offer.get("status") == "receive"]
                detail.configure(values=targets)
                detail.set(selected_detail if selected_detail in targets else next(iter(targets), ""))
                detail.pack(side="left")
                reply.pack(side="left", padx=8)
            elif api == routes.COLLECTION:
                kind = "jewel" if collection.current() == 0 else "artifact"
                rows = backend.state_debug.collection_table(kind)
                series_ids[:] = sorted(rows)
                detail.configure(values=series_ids)
                detail.set(selected_detail if selected_detail in series_ids else next(iter(series_ids), ""))
                collection.pack(side="left", padx=(0, 8))
                detail.pack(side="left")
                quantity.pack(side="left", padx=8)
            if active:
                status.set(f"{record['summary']}。回退会恢复本次操作涉及的存档字段。")
                restore.configure(state="normal")
                keep.configure(state="normal")
            elif not routes.enabled(api):
                status.set("本机尚未启用这项调试所依赖的游戏功能。")
            else:
                entity = player.get("entity", {})
                latest = f"\n上次结果　{record['summary']}" if record.get("summary") else ""
                status.set(f"当前存档　等级 {entity.get('level', '—')} · 建筑 {len(player.get('buildings', {}))}"
                           f" · 武将 {len(player.get('characters', {}))} · 装备 {len(player.get('equips', {}))}{latest}")
                if api == routes.COLLECTION and not series_ids:
                    status.set("本地没有可用的收藏系列。")
                elif api != routes.FRIEND or targets:
                    run.configure(state="normal")
                else:
                    status.set("当前角色没有收到待处理的好友申请。")
        except Exception as exc:
            status.set(str(exc))

    def execute():
        pid = current_id()
        api, desc = actions[choice.get()]
        if not messagebox.askokcancel(choice.get(), desc, parent=root):
            return
        try:
            params = {}
            if api == routes.ADD_EXP:
                params = {"buildingExp": int(amount.get())}
            elif api == routes.COMPLETE_QUEST:
                params = {"questType": "story", "questId": 1}
            elif api == routes.ENCOUNTER:
                params = {"playerId": pid, "questType": "story",
                          "info": {"monsterId": f"q_boss_0001_{detail.current() + 1:02}", "debug": {}}}
            elif api == routes.FRIEND:
                params = {"receivePlayerId": pid, "sendPlayerId": detail.get(),
                          "reply": "ok" if reply.current() == 0 else "excuse"}
            elif api == routes.COLLECTION:
                kind = "jewel" if collection.current() == 0 else "artifact"
                series_id = detail.get()
                row = backend.state_debug.collection_table(kind)[series_id]
                params = {"type": kind, "seriesId": series_id,
                          "ids": {str(index): int(quantity.get()) for index, item in enumerate(row["items"], 1)
                                  if backend.state_debug.collection_item(item)}}
            backend.local_request(api, pid, params)
            feedback.set("已执行。回客户端重新打开相应页面可查看变化。")
        except Exception as exc:
            feedback.set(str(exc))
        refresh()

    def finish(restore_changes):
        pid = current_id()
        if not restore_changes and not messagebox.askokcancel(
                "保留修改", "确认保留本次修改并结束其回退记录？", parent=root):
            return
        try:
            backend.check_server()
            _, record = backend.view(pid, backend.state_namespace)
            backend.state_debug.finish(pid, record, restore=restore_changes)
            feedback.set("已回退。" if restore_changes else "已保留修改。")
        except Exception as exc:
            feedback.set(str(exc))
        refresh()

    def finish_migration(restore=True):
        if not restore and not messagebox.askokcancel("保留移籍", "保留当前国家、军师、费用与冷却，结束本轮移籍回退记录？", parent=root):
            return
        try:
            backend.check_server()
            backend.migration.finish(current_id(), restore=restore)
            feedback.set("已恢复移籍前国家、军师、小判和冷却。重新打开客户端页面读取。" if restore else "已保留移籍并结束本轮回退记录。")
        except Exception as exc:
            feedback.set(str(exc))
        refresh()

    run = ttk.Button(bar, text="执行", command=execute)
    restore = ttk.Button(bar, text="回退本次", command=lambda: finish(True))
    keep = ttk.Button(bar, text="保留修改", command=lambda: finish(False))
    for widget in (run, restore, keep):
        widget.pack(side="left", padx=(0, 8))
    ttk.Button(bar, text="恢复移籍前", command=finish_migration).pack(side="left", padx=(0, 8))
    ttk.Button(bar, text="保留移籍", command=lambda: finish_migration(False)).pack(side="left")
    choice.bind("<<ComboboxSelected>>", refresh)
    collection.bind("<<ComboboxSelected>>", refresh)
    note.bind("<<NotebookTabChanged>>", refresh)
    return refresh


def navigator_panel(root, backend, current_id):
    status, feedback = tk.StringVar(), tk.StringVar()
    args = {"navigatorId": "navi8001101", "colorIndex": "color1"}
    ttk.Label(root, text="莫莉卡 · 原表价格238小判，租期30天。先用物品发放补足测试小判；结束时先回退临近到期，再恢复租用前，最后撤回补发。",
              wraplength=480).pack(anchor="w", pady=(0, 10))
    ttk.Label(root, textvariable=status, wraplength=480).pack(anchor="w", pady=8)
    bar = ttk.Frame(root)
    bar.pack(anchor="w", pady=8)

    def refresh():
        try:
            pid = current_id()
            if not pid:
                status.set("先登录本地客户端。")
                return
            body = backend.local_request("navigator/getNavigatorDetails", pid, {"navigatorId": args["navigatorId"]})
            player, receipt = backend.view(pid, backend.navigator_namespace)
            detail = body["navigatorDetails"]["color1"]
            expiry = datetime.fromtimestamp(detail["expireAt"]).strftime("%Y-%m-%d %H:%M:%S") if detail["expireAt"] else "无"
            status.set(f"状态 {detail['status']} · 到期 {expiry}\n当前军师 {player['navigator']['id']} · 小判 {player['resources']['credit']['amount']}\n本轮租约回退记录：{'活动' if receipt.get('active') else '无'}")
        except Exception as exc:
            status.set(str(exc))

    def request(api):
        try:
            backend.local_request("navigator/" + api, current_id(), args)
            feedback.set("已完成正常军师请求。回客户端重新进入城下町读取。")
        except Exception as exc:
            feedback.set(str(exc))
        refresh()

    def finish(restore):
        if not restore and not messagebox.askokcancel("保留租约", "保留本轮小判扣费、租期和军师选择？", parent=root):
            return
        try:
            backend.check_server()
            backend.navigator.finish(current_id(), restore=restore)
            feedback.set("已恢复租用前存档。" if restore else "已保留本轮租约。")
        except Exception as exc:
            feedback.set(str(exc))
        refresh()

    for title, api in (("租用莫莉卡", "hireNavigator"), ("启用莫莉卡", "activateNavigator")):
        ttk.Button(bar, text=title, command=lambda selected=api: request(selected)).pack(side="left", padx=(0, 8))
    ttk.Button(bar, text="恢复租用前", command=lambda: finish(True)).pack(side="left", padx=(0, 8))
    ttk.Button(bar, text="保留租约", command=lambda: finish(False)).pack(side="left")
    ttk.Button(root, text="读回军师租约", command=refresh).pack(anchor="w", pady=8)
    ttk.Label(root, textvariable=feedback, wraplength=480).pack(anchor="w", pady=8)
    return refresh


def paid_pack_panel(root, backend, current_id):
    status, feedback = tk.StringVar(), tk.StringVar()
    ttk.Label(root, text="先补25小判，再开启普通测试或经典 BP「天下布武‧壹」。在原客户端按 F9 刷新价格并单抽，回编成看 G2／G4／G6。经典池按本服兼容概率选固有技。",
              wraplength=480).pack(anchor="w", pady=(0, 10))
    ttk.Label(root, textvariable=status, wraplength=480).pack(anchor="w", pady=8)

    def refresh():
        try:
            pid = current_id()
            if not pid:
                status.set("先登录本地客户端。")
                return
            body = backend.local_request("politic/boosterPack/getRemains", pid, {})
            player, receipt = backend.view(pid, backend.paid_namespace)
            pool = ("经典 BP" if receipt.get("classic") else "普通测试") if receipt.get("active") else "无"
            tiers = {f"range{letter}": f"第 {index} 档" for index, letter in enumerate("ABCDE", 1)}
            tier = tiers.get(body['creditStepCount']['singleRange'], "原价")
            status.set(f"当前单抽价格 {tier} · 小判 {player['resources']['credit']['amount']}\n本轮奖池 {pool} · 已购买 {len(receipt.get('operations', []))} 次")
        except Exception as exc:
            status.set(str(exc))

    def change(action):
        try:
            backend.check_server()
            if action in ("prepare", "classic"):
                backend.paid_booster.prepare(current_id(), classic=action == "classic")
            else:
                if action == "keep" and not messagebox.askokcancel("保留购买", "保留本轮扣费、武将和阶次？", parent=root):
                    return
                backend.paid_booster.finish(current_id(), restore=action == "undo")
            feedback.set("已完成。回退顺序：重置阶次→本轮购买→测试小判。")
        except Exception as exc:
            feedback.set(str(exc))
        refresh()

    bar = ttk.Frame(root)
    bar.pack(anchor="w", pady=8)
    for title, action in (("开启普通测试", "prepare"), ("开启经典 BP", "classic"),
                          ("恢复购买前", "undo"), ("保留本轮购买", "keep")):
        ttk.Button(bar, text=title, command=lambda selected=action: change(selected)).pack(side="left", padx=(0, 8))
    ttk.Button(root, text="读回购买阶次", command=refresh).pack(anchor="w", pady=8)
    ttk.Label(root, textvariable=feedback, wraplength=480).pack(anchor="w", pady=8)
    return refresh


def player_reset_panel(root, backend, current_id):
    from uuid import uuid4
    from app.business.local_compat.local_player_reset import API
    status,feedback=tk.StringVar(),tk.StringVar()
    ttk.Label(root,text="把当前角色恢复到新手状态，保留账号、名字和国家。先结束正在进行的测试。重置或撤回后，先重新载入游戏，再打开建筑或编成。",wraplength=480).pack(anchor="w",pady=10)
    ttk.Label(root,textvariable=status,wraplength=480).pack(anchor="w",pady=10)
    def refresh():
        try:
            pid=current_id();row=backend.player_reset.view(pid);p,_=backend.view(pid)
            status.set(f"等级 {p['entity']['level']} · 武将 {len(p.get('characters',{}))} · 建筑 {len(p.get('buildings',{}))}\n"
                       + ("有一笔重置可以撤回。" if row['active'] else "现在没有待撤回的重置。"))
        except Exception as exc:status.set(str(exc))
    def change(undo):
        if not undo and not messagebox.askyesno(
                "确定重置角色？", "这会清空当前角色的城市、武将和成长进度，回到新手状态。确定继续？",
                icon="warning", default="no", parent=root):
            return
        try:
            backend.check_server();pid=current_id()
            if undo:backend.player_reset.restore(pid)
            else:backend.local_request(API,pid,{"isCreatePlayer":True,"operationId":uuid4().hex})
            feedback.set("已完成。重新载入游戏后，再进主城查看。")
        except Exception as exc:feedback.set(str(exc))
        refresh()
    ttk.Button(root,text="重置本地角色（可撤回）",command=lambda:change(False)).pack(anchor="w",pady=8)
    ttk.Button(root,text="撤回角色重置",command=lambda:change(True)).pack(anchor="w",pady=8)
    ttk.Button(root,text="刷新角色状态",command=refresh).pack(anchor="w",pady=8)
    ttk.Label(root,textvariable=feedback,wraplength=480).pack(anchor="w",pady=8)
    return refresh


def cog_panel(root, backend, current_id):
    status,feedback=tk.StringVar(),tk.StringVar()
    ttk.Label(root,text="游戏内按 F12 可重新测试当前角色的登录。测试码两分钟有效。桌面撤回后，回游戏按「恢复原登录」。",wraplength=480).pack(anchor="w",pady=10)
    ttk.Label(root,textvariable=status,wraplength=480).pack(anchor="w",pady=10)
    def refresh():
        try:
            row=backend.cog_login.view(current_id())
            status.set("本地登录测试进行中。" if row.get('active') else "当前没有进行中的登录测试。")
        except Exception as exc:status.set(str(exc))
    def restore():
        try:
            backend.check_server();backend.cog_login.restore(current_id())
            feedback.set("测试登录已撤回。回游戏按「恢复原登录」，再刷新角色。")
        except Exception as exc:feedback.set(str(exc))
        refresh()
    ttk.Button(root,text="刷新本地登录状态",command=refresh).pack(anchor="w",pady=8)
    ttk.Button(root,text="撤回测试登录",command=restore).pack(anchor="w",pady=8)
    ttk.Label(root,textvariable=feedback,wraplength=480).pack(anchor="w",pady=8)
    return refresh


def gigantic_panel(root, backend, current_id):
    from uuid import uuid4
    from app.business.local_compat.local_gigantic import PHASE, CHAIN

    status, feedback = tk.StringVar(), tk.StringVar()
    ttk.Label(root, text="开启30分钟本地阶段测试场。原PC按F11，通过正常API报名和读回；此处推进阶段/连锁，逐次撤回后结束。不产生战斗、伤害和结算奖励。", wraplength=480).pack(anchor="w", pady=(0, 10))
    ttk.Label(root, textvariable=status, wraplength=480).pack(anchor="w", pady=8)

    def refresh():
        try:
            ledger, receipt = backend.gigantic.view(current_id())
            if not ledger.get("active"):
                status.set("当前没有大合战测试场。")
                return
            body = backend.gigantic.projection(ledger)
            status.set(f"阶段 {body['phase']:g} · 连锁 {body['chain']:g} · 首领血量 {body['hp']:g}\n已报名 {len(ledger['participants'])} 人 · 待撤回 {len(receipt.get('batches', []))} 次")
        except Exception as exc: status.set(str(exc))

    def change(action):
        try:
            backend.check_server()
            pid = current_id()
            if action == "prepare": backend.gigantic.prepare(pid)
            elif action == "undo": backend.gigantic.undo(pid)
            elif action == "finish": backend.gigantic.finish(pid)
            else: backend.local_request(action, pid, {"operationId": uuid4().hex})
            feedback.set("已完成。回原PC按读回确认。")
        except Exception as exc: feedback.set(str(exc))
        refresh()

    for actions in ((("开启测试场", "prepare"), ("推进阶段", PHASE), ("推进连锁", CHAIN)),
                    (("撤回最后一步", "undo"), ("结束测试场", "finish"))):
        bar = ttk.Frame(root); bar.pack(anchor="w", pady=5)
        for title, action in actions:
            ttk.Button(bar, text=title, command=lambda selected=action: change(selected)).pack(side="left", padx=(0, 8))
    ttk.Button(root, text="读回共享账本", command=refresh).pack(anchor="w", pady=8)
    ttk.Label(root, textvariable=feedback, wraplength=480).pack(anchor="w", pady=8)
    return refresh


def national_power_panel(root, backend, current_id):
    from uuid import uuid4
    from app.business.local_compat.local_national_power import ADD, RESET, SWITCH, READ, RANK

    status, feedback = tk.StringVar(), tk.StringVar()
    ttk.Label(root, text="开启30分钟本地金钱供纳测试期；原PC按F10，正常供纳1000金钱。原国政资源用兼容面板替代，无战争和历史排名。加分、清零、开关与正常供纳共用账本，最后逐次撤回再结束。",
              wraplength=480).pack(anchor="w", pady=(0, 10))
    ttk.Label(root, textvariable=status, wraplength=480).pack(anchor="w", pady=8)

    def refresh():
        try:
            pid = current_id()
            if not pid:
                status.set("先登录本地客户端。")
                return
            ledger, receipt = backend.national.view(pid)
            if not ledger.get("active") or ledger.get("owner") != pid:
                status.set("当前没有本角色的国力测试期。")
                return
            body = backend.local_request(READ, pid, {})
            rank = backend.local_request(RANK, pid, {})["brief"]
            status.set(f"国力 {body['nationalPower']:g} · 供纳 {body['dedication']:g} · 排名分 {rank.get('score', 0):g}\n排名加分 {'开' if ledger['rankingEnabled'] else '关'} · 待撤回 {len(receipt.get('batches', []))} 次")
        except Exception as exc:
            status.set(str(exc))

    def change(action):
        try:
            backend.check_server()
            pid = current_id()
            if action == "prepare": backend.national.prepare(pid)
            elif action == "undo": backend.national.undo(pid)
            elif action == "finish": backend.national.finish(pid)
            else:
                params = {"operationId": uuid4().hex}
                if action == ADD: params["score"] = 7
                backend.local_request(action, pid, params)
            feedback.set("已完成。回原PC刷新国力与排名读回。")
        except Exception as exc:
            feedback.set(str(exc))
        refresh()

    for actions in ((("开启测试期", "prepare"), ("供纳加7", ADD), ("清零供纳", RESET)),
                    (("切换排名加分", SWITCH), ("撤回最后一步", "undo"), ("结束测试期", "finish"))):
        bar = ttk.Frame(root)
        bar.pack(anchor="w", pady=5)
        for title, action in actions:
            ttk.Button(bar, text=title, command=lambda selected=action: change(selected)).pack(side="left", padx=(0, 8))
    ttk.Button(root, text="读回共享账本", command=refresh).pack(anchor="w", pady=8)
    ttk.Label(root, textvariable=feedback, wraplength=480).pack(anchor="w", pady=8)
    return refresh


def collection_reward_panel(root, backend, current_id):
    status, feedback = tk.StringVar(), tk.StringVar()
    ttk.Label(root, text="在游戏收藏页领取奖励。这里按相反顺序撤回本轮所有领奖；再撤回补发的藏品。",
              wraplength=480).pack(anchor="w", pady=(0, 12))
    ttk.Label(root, textvariable=status, wraplength=480).pack(anchor="w", pady=8)

    def refresh():
        undo.configure(state="disabled")
        try:
            pid = current_id()
            if not pid:
                status.set("请先登录本地客户端。")
                return
            _, receipt = backend.view(pid, backend.collection_reward_namespace)
            if receipt.get("active"):
                status.set(f"本轮已领取 {len(receipt['operations'])} 次。奖品已使用或藏品发生冲突时保留当前存档。")
                undo.configure(state="normal")
            else:
                status.set("当前没有待撤回的收藏领奖。")
        except Exception as exc:
            status.set(str(exc))

    def restore():
        try:
            backend.check_server()
            backend.collection_rewards.restore(current_id())
            feedback.set("已撤回本轮领奖。重新打开收藏和武将面板读回；藏品补发可继续单独回退。")
        except Exception as exc:
            feedback.set(str(exc))
        refresh()

    undo = ttk.Button(root, text="撤回本轮领奖", command=restore)
    undo.pack(anchor="w", pady=8)
    ttk.Button(root, text="刷新领奖记录", command=refresh).pack(anchor="w", pady=8)
    ttk.Label(root, textvariable=feedback, wraplength=480).pack(anchor="w", pady=8)
    return refresh


def turf_panel(root, backend, current_id):
    from app.business.local_compat.local_turf_campaign import WITHDRAW
    from app.business.war_campaigns_events import replay_turf_roster, turf_war_phase

    campaign = backend.turf_campaign
    status, details, feedback = tk.StringVar(), tk.StringVar(), tk.StringVar()
    ttk.Label(root, text="开启测试场后，回原客户端城下町自动报名。退出本场后，重新进入城下町可查看结果。",
              wraplength=480).pack(anchor="w")
    bar = ttk.Frame(root)
    bar.pack(fill="x", pady=12)
    actions = ttk.Frame(root)
    actions.pack(fill="x", pady=(0, 12))
    ttk.Separator(root).pack(fill="x")
    ttk.Label(root, textvariable=status).pack(anchor="w", pady=(10, 5))
    ttk.Label(root, textvariable=details, wraplength=480).pack(anchor="w")
    ttk.Label(root, textvariable=feedback, wraplength=480, foreground="#8a4a00").pack(anchor="w", pady=(8, 0))

    undo = None

    def membership(plan, member):
        fields = list(plan["battlefields"].values())
        field = member["battlefield"]
        team = {"east": "东军", "west": "西军"}[member["team"]]
        location = f"战场 {fields.index(field) + 1}" if field in fields else "待选择战场"
        return f"{team} · {location}"

    def refresh():
        nonlocal undo
        undo = None
        start.configure(state="disabled")
        stop.configure(state="disabled")
        withdraw.configure(state="disabled")
        restore.configure(state="disabled")
        try:
            event = campaign.active()
            roster = replay_turf_roster(event) if event else None
            phase = turf_war_phase(event, campaign.clock(), roster=roster) if event else "closed"
            if phase == "closed":
                status.set("当前无开放的本地测试合战")
                details.set("")
                if current_id():
                    start.configure(state="normal")
                return
            plan = event["plan"]
            pid = current_id()
            mine = roster.members.get(pid)
            prior = roster.withdrawn.get(pid)
            end = datetime.fromtimestamp(plan["closesAt"]).strftime("%H:%M:%S")
            status.set(f"{'准备中' if phase == 'scheduled' else '报名开放'} · {end} 结束")
            if prior:
                details.set(f"当前角色已退出本场。可恢复至 {membership(plan, prior['member'])}。")
                undo = (plan["eventId"], pid, prior["seq"])
                restore.configure(state="normal")
            elif mine:
                details.set(f"当前角色已加入{membership(plan, mine)}。")
                withdraw.configure(state="normal")
            else:
                details.set("当前角色未报名。客户端读取开放场次后会自动报名。")
            stop.configure(state="normal")
        except Exception as exc:
            status.set(str(exc))
            details.set("")

    def change(open_campaign):
        try:
            backend.check_server()
            if open_campaign:
                campaign.start()
                feedback.set("测试场已创建。")
            else:
                event = campaign.active()
                if not event:
                    raise ValueError("当前没有可结束的测试场。")
                campaign.stop(event["plan"]["eventId"])
                feedback.set("测试场已结束。重新进入城下町可刷新活动状态。")
        except Exception as exc:
            feedback.set(str(exc))
        refresh()

    def withdraw_current():
        try:
            backend.local_request(WITHDRAW, current_id(), {})
            feedback.set("已退出本场。回原客户端城下町可刷新状态。")
        except Exception as exc:
            feedback.set(str(exc))
        refresh()

    def restore_current():
        try:
            if not undo or undo[1] != current_id():
                raise ValueError("请先选择当前要恢复的角色。")
            backend.check_server()
            campaign.restore_withdrawal(*undo)
            feedback.set("报名和战场已恢复。")
        except Exception as exc:
            feedback.set(str(exc))
        refresh()

    start = ttk.Button(bar, text="开启 30 分钟测试场", command=lambda: change(True))
    stop = ttk.Button(bar, text="结束测试场", command=lambda: change(False))
    withdraw = ttk.Button(actions, text="退出本场", command=withdraw_current)
    restore = ttk.Button(actions, text="恢复退场前", command=restore_current)
    start.pack(side="left", padx=(0, 8))
    stop.pack(side="left")
    withdraw.pack(side="left", padx=(0, 8))
    restore.pack(side="left")
    return refresh
