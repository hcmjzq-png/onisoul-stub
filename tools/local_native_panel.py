"""Native F8 console entry in the existing desktop workbench."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

if __package__:
    from .local_debug_surface import rollback, status
else:
    from local_debug_surface import rollback, status


def native_panel(root, backend, current_id):
    frame = ttk.Frame(root, padding=16)
    frame.pack(fill="both", expand=True)
    title, feedback = tk.StringVar(), tk.StringVar()
    ttk.Label(frame, text="客户端 F8 控制台", font=("Microsoft YaHei UI", 16)).pack(anchor="w")
    ttk.Label(frame, textvariable=title).pack(anchor="w", pady=8)
    text = tk.Text(frame, wrap="word", height=14, relief="flat", font=("Microsoft YaHei UI", 10))
    text.pack(fill="both", expand=True)
    text.insert("end", "在原 PC 游戏内按 F8 打开，默认隐藏。D 保留原时钟与战斗按钮。\n\n"
                "战斗：编辑环境、幻魔与 bot 字段；可把改动带到下一场战斗。"
                "useFullDebug 会绕过战斗 HTTP 与奖励结算。原生按钮提供日志、慢放和回放。\n\n"
                "主城：打开与关闭建筑、生产、农地、背包、编成、错误窗口、造装备、找物品、造武将。\n\n"
                "测试窗：脚本、导航、音效、BGM、资源、棋盘、我的页、输入与选战斗。"
                "原生窗口的场景依赖会在游戏中报告；缺失功能保留待验证。\n\n"
                "日志：128 条缓冲、关键字筛选、警告与错误筛选；保留已有日志回调。\n\n"
                "游戏内 Restore tools 还原字段、挂载组件、播放速度与日志回调。"
                "这里的回退按钮恢复安装前客户端包，页头右键 Reload 后生效。")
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
