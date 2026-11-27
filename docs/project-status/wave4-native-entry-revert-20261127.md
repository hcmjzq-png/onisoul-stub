# Wave 4 原生巨恶入口止损

2026-11-27，按 owner 明确批准，仅撤销本地客户端 `ONI_GIGANTIC_NATIVE_SCENE` 原生入口，恢复旧 COMPAT 入口。
服务端保持 main `e73d7abed362815c24e29308603f8a59a7cb6d6e`；Item25、新版 OnReply、Portal、001／002 战斗背景、结果 HTML、恶鬼与物语后端保留。

- 按最新规矩只备份一份现役主程序及演出／资源清单：**4,452,158 字节**，另有校验回执；没有再做全量冷备份。
- 备份位于私有 Wave 4 交付目录的 `pre-revert-native-entry/`；三个原主程序均为同一 SHA256，保存一份并记录全部恢复目标。
- 三个分发位置切回 SHA256 `e8ff88b85af80e90a55606b7c014686ec524d544d96eac88dc5d7ac596110fc7`，4,057,918 字节，MD5 `776905cf359ec57a492f7ff510a07beb`。
- 候选与此前原 Mono 四个 Item25 token／新版 OnReply 校验产物字节一致，实际入口方法保留 COMPAT 逻辑，未编入原生直通分支。
- 更新演出清单，并将 **rootRevision=32→33**，tableRevision=25；只重启既有 Stub，代理、Portal 与 MySQL 进程保留。
- HTTP 实取 `/client/app.unity3d` 为200、上述 SHA256、`Cache-Control: no-store`；版本接口 root=33；游戏健康与 Portal `/admin/gigantic` 为200且巨恶热控开启。
- **未连接、查询、写入、备份或重启 MySQL**；MySQL 父进程与3307监听子进程身份保持不变，没有调用业务状态接口或改动存档。
- 未操作云端、启动游戏 GUI 或操作鼠标键盘；未更改其他资产，未回滚已入账的巨恶伤害／积分／奖励。

此为止损部署，原生场景回载崩溃的具体包内根因仍待修；当前 COMPAT 包需要主人重进游戏再打一场确认，不宣称已完成实机验证。
本机完整回执为私有交付目录 `revert-native-entry-result.json`。
