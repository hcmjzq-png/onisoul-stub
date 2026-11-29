"""Native F8 console entry in the existing desktop workbench."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

if __package__:
    from .local_debug_surface import rollback, status
else:
    from local_debug_surface import rollback, status


def native_panel(root, backend, current_id):
    frame = ttk.Frame(root, padding=16)
    frame.pack(fill="both", expand=True)
    title, feedback = tk.StringVar(), tk.StringVar()
    ttk.Label(frame, text="在游戏里直接打开测试工具", font=("Microsoft YaHei UI", 16)).pack(anchor="w")
    ttk.Label(frame, textvariable=title).pack(anchor="w", pady=8)
    text = tk.Text(frame, wrap="word", height=14, relief="flat", font=("Microsoft YaHei UI", 10))
    text.pack(fill="both", expand=True)
    text.insert("end", "点一下游戏画面，再按 F8。这里能一键补给、开经典卡包、准备恶鬼与巨恶、开放巡检。再按 F8 或 Esc 关闭。\n\n"
                "主城按 F9 查看当前卡包和价格，再点单抽。Shift + F9 显隐聊天。\n"
                "F7 打开每日任务，F10 测国力，F11 报名巨恶，F12 测本地登录。\n\n"
                "战斗里按 D 打开原游戏的战斗按钮。F8 的战斗页还可以慢放、读战斗记录或做离线演练。\n\n"
                "用游戏内的「还原游戏内设置」收起临时工具、恢复播放速度。要恢复安装前的客户端版本，用下面的回退按钮，再在游戏页头右键重新载入。")
    text.configure(state="disabled")
    controls = ttk.Frame(frame)
    controls.pack(fill="x", pady=8)
    ttk.Label(frame, textvariable=feedback, wraplength=560).pack(anchor="w")

    def refresh():
        try:
            title.set(status(backend.debug_settings)["message"])
        except (OSError, ValueError, KeyError) as error:
            title.set(str(error))

    def restore():
        if not messagebox.askyesno("确定回退游戏内工具？", "会恢复安装前的客户端版本。确定继续？",
                                   icon="warning", default="no", parent=root):
            return
        try:
            backend.check_server()
            feedback.set(rollback(backend.debug_settings)["message"])
        except (OSError, ValueError, KeyError) as error:
            feedback.set(str(error))
        refresh()

    ttk.Button(controls, text="刷新安装状态", command=refresh).pack(side="left", padx=(0, 10))
    ttk.Button(controls, text="回退客户端工具", command=restore).pack(side="left")
    refresh()
    return refresh
