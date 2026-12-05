# G7 后续考据与验收

## 万能进化祭品阶名

本地 PC 归档 `tableAssets_tables` 中，`item01.parameterId` 指向 `character`，`item01.nameId` 指向 `item01Message`。原 PC `DeckScene.checkWildCard` 用 `65536 - characterCode < 10` 识别万能祭品，本服用 `65537 - characterCode` 对齐编号阶。贰、参的原表名称与日服公告交叉吻合。其余七条在这版原 PC 表同名，日服后续公告补足了各阶后缀，中文版沿用原 PC 名称、括号与数字字形规范。

| 阶 | `item01` | `characterCode` | 中文供表名称 | 出处 |
| --- | --- | ---: | --- | --- |
| G1 | `item01_0134101` | 65536 | 万能进化祭品【壹】 | [卡普空 2014-07-24 奖励公告](https://www.4gamer.net/games/150/G015000/20140724073/)，另见[日服黄鬼签清单转载](https://forum.gamer.com.tw/C.php?bsn=22241&gothis=63735&page=4&snA=1530) |
| G2 | `item01_0206901` | 65535 | 万能进化祭品【贰】 | 原 PC 表及[卡普空 2013-08-08 公告](https://www.famitsu.com/news/201308/08038095.html) |
| G3 | `item01_0207001` | 65534 | 万能进化祭品【参】 | 原 PC 表及[卡普空 2013-08-22 公告](https://www.gamer.ne.jp/news/201308220014/) |
| G4 | `item01_0207101` | 65533 | 万能进化祭品【四】 | [卡普空 2014-06-05 奖励清单](https://www.4gamer.net/games/150/G015000/20140605089/)及[台版 G4 公告](https://gnn.gamer.com.tw/detail.php?sn=97340) |
| G5 | `item01_0207201` | 65532 | 万能进化祭品【伍】 | [卡普空 2014-06-05 奖励清单](https://www.4gamer.net/games/150/G015000/20140605089/)及[台版 G5 公告](https://gnn.gamer.com.tw/detail.php?sn=99438) |
| G6 | `item01_0207301` | 65531 | 万能进化祭品【六】 | [卡普空 2014-06-05 奖励清单](https://www.4gamer.net/games/150/G015000/20140605089/) |
| G7 | `item01_0207401` | 65530 | 万能进化祭品【七】 | [卡普空 2014-06-05 奖励清单](https://www.4gamer.net/games/150/G015000/20140605089/) |
| G8 | `item01_0207501` | 65529 | 万能进化祭品【八】 | [卡普空 2014-04-03 奖励公告](https://www.4gamer.net/games/150/G015000/20140403067/) |
| G9 | `item01_0207601` | 65528 | 万能进化祭品【九】 | [卡普空 2014-04-24 奖励公告](https://www.4gamer.net/games/150/G015000/20140424107/) |

PC 原表未找到编号 G10 的 `item01`／`character` 配对。台版玩家记录提及 G10 祭品，具体卡号及原版表名仍缺证据。强化祭品已有原表阶名，例如【猪】【柳】【桐】。技能继承类祭品的 `characterCode=60001` 共用分类，无法还原某张卡的阶名。两类均保留原表。已查 PS3 日版安装包内 `Media/resources.assets`、`sharedassets0–4`、`level0–3` 和 `Raw/assets/scene` 的 60 个包。内置清单列出 `tableAssets` 等逻辑名，未找到相关可读表，未用于补录。另查阅了 [日文攻略 Wiki](https://wikiwiki.jp/onimusyasoul/)、[台版活动记录](https://forum.gamer.com.tw/Co.php?bsn=22241&sn=72725)及[台版祭品开放公告](https://www.games.idv.tw/news.php?nid=9579)。

## 原服觉醒与属性重置

| 规则 | 条件与花费 | 结果与上限 | 证据及缺口 |
| --- | --- | --- | --- |
| 普通进化开眼 | 当前阶满级，使用同武将或万能祭品。费用、概率取 `characterGrade`，成功才升阶。PC 回调读取 `learningSkills`，未见开眼单独扣费。 | 巴哈记录常规三槽 G2/G4/G6。官方也有发卡时已带候选固有技的活动，G8 没有新增开眼。 | **原版证据**。入手预置、跨阶揭示都存在样例。无原服空槽触发、各候选权重或保底证据。见 [GAME Watch 实玩](https://game.watch.impress.co.jp/docs/news/568916.html)、[巴哈新手指南](https://forum.gamer.com.tw/Co.php?bsn=22241&sn=4031)、[卡普空奈多氏公告](https://www.4gamer.net/games/150/G015000/20140227077/)、[G8 开放访谈](https://www.famitsu.com/news/201310/18041865.html)。 |
| 进行付费换技 | `deck/setSkillSlot` 和 `skill_slot_payment` 对应 G2/G4/G6。原表 `card` 为 500/900/1500，`credit` 为 5/15/30。 | `skillRefreshG2/G4/G6` 分别有 200/235/158 条，含 `rate` 和 `rate_credit`。 | **原版证据**。这些表属于换技路径，普通进化的抽取时点、必出条件和上限无法由它们倒推。 |
| 普通进化后的三围 | 同普通进化条件与费用。原 PC `characterLevel` 有等级经验、三围增量和 `cap`。 | 例如 G6/100 的 `cap=14100`，G7/1 为 14785，G7/100 为 15775，G10/100 为 20000。客户端读服务器返回的总三围和吃石增量。 | **原版证据**支持显示字段与表上限。没有普通升阶如何重算练级增量、吃石或封顶溢出的原服算法，也未找到独立三围重置的费用、次数或协议。 |
| G10 后转生 | G10、满级、攻防知全满，用同武将或万能进化祭品。PC 归档 G10/100 上限为 20000，仍需其他版本资料核对。 | 原服公告确认可获得极限化、巨恶连击等效果，2014-10 公告确认当时已开放转生 G4。PS3 攻略记录转生后能力下降。 | **原版证据**见[转生发布公告](https://www.famitsu.com/news/201401/23046971.html)、[两周年公告](https://www.4gamer.net/games/150/G015000/20141023063/)。[PS3 奖杯攻略](https://himatrophy.com/trophy-matome/ps3/%E9%AC%BC%E6%AD%A6%E8%80%85-soul)是玩家记录。金钱、成功率、旧石是否保留、重置值和最终转生上限待证。 |

一周年访谈提到 G7 开放时新增了开眼内容，未给出普遍 G7 门槛或第四槽规则。本批沿用 PC 保存的逐槽 `learning` 字段，不从版本上线内容倒推通用门槛。[卡普空一周年访谈](https://www.famitsu.com/news/201310/18041865.html)

**本服设计**。成功进化等级归 1、经验归零，保留总三围和吃石。已存技能按 `learning` 跨档显示。旧卡的空槽仅在本次跨 G2/G4/G6 时使用现行兜底池，已存技能和继承技保留。

**待 owner 拍板**。现有资料足以确认开眼门槛，原服抽取规则和属性重置仍缺。待确认是否正式采用现行旧卡空槽兜底及三围保留作为本服长期规则。若要实现转生或重算三围，需先确定扣费、保留项、算法与旧档迁移。

## 进化费用活动与实机验收

日服公告可证曾办过半价活动。本服本次按 owner 批准使用一折。发布时以服务端 `eventCoef.grade_up_cost_coef` 的有效值切换，活动开为 `0.1`，结束设回 `1`，费用为 `characterGrade.cost // 10` 或原价。舍弃不足一金为本服设计。成功、失败扣同一笔金，进化概率沿用原表。[卡普空半价公告](https://www.4gamer.net/games/150/G015000/20140227077/)

原 PC `DeckConflate_Evo.startCall` 用 `getCost` 设置预览金额和余额门槛。其调用的 `CharacterGradeTableAccessor.getGradeUpCost` 直接读 `characterGrade.cost`，未读费用系数。配对发布时，`tools/build_character_grade_release.py --evolution-campaign` 生成折后预览供表和服务端 `eventCoef.json`，关闭时省略该开关重建。已装 G7 主包可加 `--table-only`。服务端 `characterGrade.json` 始终使用原价。每次在既有本地服备份后配对替换供表与服务端系数，提高 `tableRevision`，重启现有后端并重开客户端。回退配对恢复备份。

1. 从桌面「鬼武者魂－本地测试」重开。打开武将养成 → 进化，准备满级 G4 和同卡或有明确阶名的万能祭品。核对活动预览及实际扣款 30,000 金、结算后材料退役和重登余额。G5／G6 对应 40,000／60,000 金。测试余额恰等于费用和少 1 金时的按钮或服务端结果。
2. 原价发布后 G4/G5/G6 预览及扣款应为 300,000／400,000／600,000 金。核对所发放的 G1、G4–G9 万能祭品阶名。使用既有本地测试卡，原 PC 客户端待批次回归。
