# 本地原客户端调试叠层

使用既有「本地测试服」客户端正常登录。进入游戏后按 `D` 切换服务器时钟和主城调试叠层，在主城按 `R` 切换客户端版本行。战斗场景内按 `D` 切换原生战斗工具，可查看 `executeBattle` 日志和控制战斗播放速度。叠层默认隐藏，保持游戏的原始尺寸。

构建工具修改 `GlobalDebugMenu`、`ClockTimer`、`PoliticDebugMenu` 和 `BattleTestButtons` 的八个 IL 方法。主城调试绘制在日志和版本行之后返回，跳过改存档按钮。测试仍使用正常登录和服务端鉴权。

## 本地构建和回退

以本地测试代理实际下发的 `app.unity3d` 为输入，确认 `/client/status` 返回 `local-test` 后记录原包 SHA-256。从仓库根目录运行构建命令。

```powershell
python -m tools.build_local_native_debug --source <app-input> --source-sha256 <sha256> --output <app-output>
```

输出需使用新路径。保留原包后替换本地测试服正在提供的包，核对代理重新下载后的 SHA-256，再从同一个客户端入口重开游戏。回退时恢复备份包并重开游戏。

设置 `ONI_NATIVE_DEBUG_TEST_BUNDLE` 指向原包后，可通过 `python -m unittest discover -s tests -p test_local_native_debug.py -v` 验证变化仅限预定的八个方法。

## 验收记录

本地测试代理回包为 HTTP 200，下发包的 SHA-256 与构建产物一致。原包备份与替换前的 SHA-256 一致。使用原包跑过八方法范围回归。客户端内叠层和战斗工具待登录后验收。
