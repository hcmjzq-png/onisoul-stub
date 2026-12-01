# 天下割据战选场恢复

## 原版素材和本地入口

- 两个同名 PS3 原包 `turfWarBrief`、`turfWarBriefAssets` 已转换到 PC WebPlayer，保持全部序列化文件、对象 ID、对象类型和原纹理像素。按 PC 的托管类型布局及原生全局资源重绑。`TurfWarDetailSide` 的已存原包比 PS3 程序集少一个末尾字段，按原对象实际字节读取。
- 本地 PC 进入活动直接走 `PoliticButton.goTurfWarBrief` 的正常开放期切场。`PoliticFSMStartup.loginWait` 原来会在开放期选用 `scr2_000003_01`，实测资源返回 404，主城操作仍被锁住。本地继续使用已有的普通登录开场。`po_mission_00015` 的任务脚本及完成条件沿用原逻辑。
- `bfn001`、`bfn002`、`bfn003` 原图缺失时，在详情原有说明文字中显示战场表名称。详情打开前会依次查询东西两军的 `ranking/getTopRankersInTurfWar`。目前本地活动支持报名与选场，因此返回空榜，供两个原生回调完成。
- 地图从 `getWarSituation` 读倒计时。开放、结束和刷新时间取自本地场次声明。没有援军时给原客户端识别的负值，实机显示正常倒计时和两军战况。

## 构建与回退

`tools/dump_turf_war_layout.ps1` 从原 PS3 和 PC 程序集读取布局。`tools/port_ps3_turf_war_scene.py` 转换并验证两个原包。`tools/build_turf_war_client.py` 从当前本地代理实际下发的 `app.unity3d` 构建入口补丁，比较确认其余 24 个条目逐字节保留。构建产物、源素材与账号数据在本地保存。

本地安装按在用主包及资源清单摘要进行，两个场景包、主包、演出清单和 revision 的代理回包均有校验。原文件和摘要保存在既有本地运行目录的 `backups/turf-war-entry-20261130/`。回退时先比对当前摘要，再恢复前像或移除本批新增的两包，随后重载本地服务与客户端。

## 原 PC 验收

- 本地测试端从主城点「天下割据战」后直接打开地图。两个场景包 HTTP 200，本批入口无 `scr2_000004_01` 请求。打开大三岛、川中岛、人取桥三处详情，各自的双阵营榜单查询均 HTTP 200。
- 在大三岛点「决定」，`turfWar/entryBattlefield` HTTP 200，地图显示「参战中」。从地图返回主城，再关闭客户端并重登，同一角色读回东军 `battlefield_0000301`，地图仍显示「大三岛合战 参战中」及正常倒计时。现有 MySQL 的本次测试日志各有一条报名和选场记录，验收场已关闭。
- 定向单测 6 项通过。本地补丁已安装，云端部署待独立确认。地图背景音乐包仍返回 404。移植包上可见 PS3 的目标奖励按钮，原 PC 没有对应处理。本轮范围到选场，战斗对手查询、计分、奖励和正式排行仍待接入。

## 实机反馈与对手场景分离

`bundle`：2014 PC 的 `PoliticButton.goTurfWarBrief:839–869` 打开 `turfWarBrief`；`TurfWarBriefCache.setup:349–393` 在开放期自动报名；`TurfWarWorldMap.onEntryBattlefield:291–326` 提交选场并留在地图。已经选场时，详情「次」走 `TurfWarDetailCenter.onPushDecide:160–170`，原代码设置 `IsDecisiveBattle` 后加载共用 `vsSetting`。`vsSetting.setUp:193–214` 通过该标记关闭普通合战国家面板、启用 `decisiveBattleSituation`，`BattleSkipBtn.onFinishBattle:47–52` 两个模式也共用返回场景。`StreamingSceneChanger._process:154–191` 依照传入名字请求并加载引擎关卡。网关日志记录了 `entryBattlefield` 后的 `vsSetting` 包请求和天下割据战的 `getRivals2`，确认共用切场源于客户端。

已检查本机 PC 源快照、在用 PC 资源和 PS3 原载荷 `Raw/assets/scene` 的 60 包。PS3 有 `BuildPlayer-turfWarBrief` 及其 `turfWarBriefAssets`，也有内置天下割据战面板的 `vsSetting` 及 `vsSettingAssets`。本机另有同名 Android 条目。经核对的 PC 切场链与 PS3 包目录均未发现原版独立的天下割据战对手场景。两个已移植原地图包继续承载报名、选场、详情和排行入口。

本地兼容切场 `turfWarFieldLocal` 使用存量移植包中原生的 `decisiveBattleSituation`、对手和组队控件。新场景及预制件、内嵌依赖使用独立标识，普通合战国家／排名／领奖面板在该场景中关闭。天下割据战全动画战斗结算回专用对手场景，返回按钮回原地图；普通合战入口和结算仍走原 `vsSetting`。两者继续调用原版共用动画渲染器，匹配和战报照原 `turfWar` 分支，由 `getSelfRecord`、`getRivals2`、`executeBattle`、`getVsBattleLogs` 和 `getVsReplayData` 提供数据。地图列表和排行保留原 `ranking/getTopRankersInTurfWar` 及 `getRankersInTurfWar`、`getDailyRankersInTurfWar`。排行网页按 `HTMLRankingMediator_Tenka.getCaptionImageName:66–92` 的 `turfnew_` 标识显示对应军别和日榜／总榜。

`bfn001/002/003` 原名牌包在已查资源中缺失，沿用原目录表名称并隐藏空纹理。`music.json` 证实 `music_war` 请求 `mm_18`，本地用封包并回读校验的 OST 18 补缺，原 PC 编码和循环点待验证。期末原结果页与计奖规则仍缺，本轮战斗结算和战报依据现有本地实现。

`python -m tools.build_turf_war_field` 基于已校验的 PC UnityWeb 供体生成两个本地专用包。`build_turf_war_client.py --field-only` 应用于已装地图补丁的主包，另外 24 个条目逐字节保留。检查了新包的对象、脚本、纹理、Shader、文件依赖、相机及遮罩，并用原 PC Mono 对三个改动方法执行离线 JIT。定向测试及资源测试 145 项通过，既有 P0 六包独立校验 0 问题。既有本地 MySQL 会话经代理成功读取战况、对手、战绩、战报列表和排行。安装后 80／18081／18082 身份为同一本地测试服，新包、主包、网页和 revision 均匹配代理响应摘要。极简回退前像和摘要在本地 `backups/turf-war-field-20261130/`。原 PC 画面、点击出战及音频播放待实机验收。

战报重放的命名空间回归使用同一代归档前后像。现役动画预制件额外带有已记录的粒子修复，其 SHA256 与该修复的校验交付一致，依赖路径也与归档重放预制件一致。 [现役战斗预制件记录](battle-reincar-fix-20261127.md)
