# 天下割据战接口批次与晚间验收

本次按原 PC 的正常消费者清点 19 条接口分支。此前 7 条已接，另有 12 条待补，其中战场详情榜原来回空表。本批接了 11 条，累计 18 条可在本地返回业务数据或处理写入。另查到 7 条仅见 `WebApiClient` 包装器，独立重放端点已作为兼容别名接入，其余六条仍无正常客户端调用依据。

| 范围 | 接口 | 当前可验 |
| --- | --- | --- |
| 入口与对战（此前 7 条） | `common/getEventStatuses`、`turfWar/getWarSituation`、`turfWar/entryWar`、`turfWar/entryBattlefield`、`battle/getSelfRecord`、`battle/getRivals2`、`battle/executeBattle` | 已接，战况和个人积分由本批的胜场记录驱动。 |
| 履历与重放（本批 2 条） | `battle/getVsBattleLogs`、`battle/getVsReplayData` 的 `type=turfWar` | 交战双方的攻守记录和原战报，读取时不改资源。 |
| 排行（本批 5 条） | `ranking/getTopRankersInTurfWar`、`getRankersInTurfWar`、`getDailyRankersInTurfWar`、`getBriefOfTurfWar`、`getBriefOfTurfWarDaily` | 战场头像榜、日榜、总榜、个人简表。积分、上期与阵营来自本地场次记录。 |
| 转场和阶段目标（本批 3 条） | `turfWar/moveBattlefield`、`trophy/getTrophyProgress`、`trophy/completeTrophy` | 每场可免费换一次战场，历史战报留在原战场。进攻达到原表档位后领原表阶段奖，重试不重复结算。 |
| 期末（本批 1 条，余 1 条） | `turfWar/getTurfWarResultLog`、`turfWar/receiveTurfWarReward` | 前者可读最近已闭场成绩，后者待补期末计奖与领取。既有本机资源未找到 `turfWarResult/turfWarResult.html`，原 PC 期末按钮仍受限。 |

本地每次进攻或守备胜利计 1 分，阶段目标只使用进攻积分。免费转场次数、排名口径及胜场积分属于本服兼容，原服上线版公式待验证。公开采访可确认防守贡献，以及曾考虑按 24 小时切换战场，未找到此 PC 版本对应的期末红魂和排行加成公式。 [开发者访谈](https://www.4gamer.net/games/150/G015000/20121026029/)

## 本机回放

- 在既有代理、Stub 和 MySQL 发了五场真实编队出战请求。攻守履历各五条，最新三条可重放。战场和排行得到五分。移动后，新战场取不到原对手，五分及历史战报仍归原战场。
- 以五个进攻胜场达成原表首档，领取 `item11_0001201` 赤魂 1000。重传同一操作返回原奖品，存档未再增加。换操作编号重复试领被拒。闭场后可读取原战报和只读成绩汇总。
- 34 项定向单测通过。回放后恢复两角色存档和测试前场次指针，保留测试审计记录与战报编号。7 个服务端文件已安装到既有本地测试端，保存回退前像，云端未部署。

本地回退前如有使用过转场的活动，先用当前服务关闭该场，旧版不能读取新增的 `moved` 日志事件。回退使用本机安装记录中的文件摘要和前像。

## 晚间原 PC 路径

继续使用大三岛准备脚本。先验「简易合战」和「合战开始」，然后从主城的「合战履历」打开天下割据战进攻记录并点重放。地图上可打开两军榜，确认原战场得分。转场放在最后操作，西军测试对手仍在大三岛。原 PC 本批未操作。 [大三岛出战路径](turf-war-execute-20261130.md#晚间原-pc-验收)
