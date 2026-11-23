# 本地原客户端调试叠层

使用既有「本地测试服」客户端正常登录。点击游戏画面内的空地，将键盘焦点交给游戏。如果字母键弹出输入法候选框，先切到英文输入。按 `D` 切换服务器时钟和主城调试叠层，在主城按 `R` 切换客户端版本行。战斗场景内按 `D` 切换原生战斗工具，可查看 `executeBattle` 日志和控制战斗播放速度。叠层默认隐藏，保持游戏的原始尺寸。

构建工具修改十个 IL 方法。`BattleEnvironment.Start` 挂载原客户端的 `BattleTestButtons`，`Quest.OnGUI` 显示原生 `Debug Step`。主城调试绘制在日志和版本行之后返回。测试使用正常登录和服务端鉴权。

## 用 Debug Step 跳到战前

本地「鬼物语 → 领内巡检篇 → 第一话或第二话」中，出阵后按 `D`，点左侧 `+30`，再点 `to QuestSelect` 并重新出阵。进度上限是 14/15。开场对白仍会播放，结束后点一次正常的「探索」即可触发遭遇。已完成或已有战斗结果的进度原样返回。

`debug/setQuestStep` 的请求字段 `token`、`questType`、`questId`、`chapterId`、`areaId`、`step` 来自客户端 bundle。回包的 `succeeded` 与 `now` 沿用 Stub 信封，`step` 是本地确认值，原服调试回包字段待验证。接口要求本地巡检资源已启用并具有有效会话，修改的是当前会话玩家的巡检进度。

## 本地构建和回退

以本地测试代理实际下发的 `app.unity3d` 为输入，确认 `/client/status` 返回 `local-test` 后记录原包 SHA-256。从仓库根目录运行构建命令。

```powershell
python -m tools.build_local_native_debug --source <app-input> --source-sha256 <sha256> --output <app-output>
```

输出需使用新路径。保留原包后替换本地测试服正在提供的包，核对代理重新下载后的 SHA-256。已有登录会话时，可在游戏画面上方的黑色页头右键选择 `Reload`，然后在标题画面点「请点击」。回退时恢复备份包，再重新加载客户端。

设置 `ONI_NATIVE_DEBUG_TEST_BUNDLE` 指向原包后，可通过 `python -m unittest discover -s tests -p "test_local*debug.py" -v` 验证 IL 修改范围、跳步边界、重试和鉴权。回退带跳步的版本时，恢复启动前备份的 Stub 文件和客户端包，然后通过本地启动器重启后端并重新加载客户端。

## 验收记录

本地测试代理回包为 HTTP 200，下发包的 SHA-256 与构建产物一致。备份与替换前的包 SHA-256 一致。使用原包跑过十方法范围回归。

本地原客户端实测 `D` 显示持续更新的服务器时间，`R` 显示 `Revision: 5`。服务器时间和左上角原有状态栏有重叠。

从「鬼物语 → 领内巡检篇 → 第一话 → 第三章」正常探索触发遭遇战。`battle/executeBattle` 返回 HTTP 200 和 `succeeded: true`，含 76 条过程事件。战斗中按 `D` 打开按钮，点击 `dump executeBattle log` 显示原生战斗日志。点击 `replay` 重播当前战斗，并实测慢放与恢复。该次回放期间抓包中只有原战斗的一条 `battle/executeBattle`。

「合战履历」曾显示「联机中断(1)」，同期履历请求为 HTTP 200，具体客户端异常原因待验证。

第一话第四章从 0/15 在原生 `Debug Step` 点一次 `+30`。客户端发出 `step: 29`，`debug/setQuestStep` 返回 HTTP 200、`succeeded: true` 和 `step: 14`。重新出阵显示 14/15。对白后点一次正常探索到 15/15，物语点仍为 40，随后 `battle/executeBattle` 返回 HTTP 200、`succeeded: true` 并进入原生战斗。
