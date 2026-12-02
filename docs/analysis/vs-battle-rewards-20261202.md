# S08.5 普通合战每战结算与国技

## 考据结论

### 原版证据

- 日服官方手册第 34 页正文已读取。普通合战对邻国，出战花费金钱。结果页分胜败、胜利获奖、战绩点／贡献度和重放等区。攻方击败强／略强／略弱／弱对手得 4／3／3／1，守方为 6／5／5／3。手册写明合战可取得白魂，未给单场数量或触发率。 [官方手册第 34 页](https://web.archive.org/web/20150506015901id_/http://cog-members.oni-soul.jp/sp/manual/page34.html)
- 4Gamer 实机图 016 已目视核对，普通合战画面以 ○／× 标记各位置胜败。官方手册第 34 页的完整结果页图 `34_11.jpg` 有正文及图位，原图归档查询无快照。第 36、47 页本轮复取受限，技能每战成长及已学技能同量沿用此前第 47 页取证。另检索 `oni-soul.wikiru.jp`，站点未返回可用攻略。 [4Gamer 实机图](https://www.4gamer.net/games/150/G015000/20120621103/SS/016.jpg) · [官方结果页图位](https://web.archive.org/web/20150506015901/http://cog-members.oni-soul.jp/sp/manual/image/34_11.jpg) · [第 47 页既有取证](normal-vs.md#技能漏字推断与官方手册恢复路径)
- 巴哈台服新手指南提及普通合战单场胜利 50 白魂，其段落已划除。官方开发报道确认白魂与普通合战关联。单场白魂数、发放条件、普通合战连胜额外倍率均待验证。城战攻略的 20 连胜与筹码增幅适用于城战。 [巴哈新手指南](https://forum.gamer.com.tw/Co.php?bsn=22241&sn=4031) · [开发运营更新汇总](https://forum.gamer.com.tw/C.php?bsn=22241&snA=1530) · [城战玩法实录](https://forum.gamer.com.tw/C.php?bsn=22241&snA=4963)
- Capcom 公告说明同国玩家投入国技发动点，全体国民享受对应效果。合战／天下的攻、防、智各档由 `kokugi` 和 `commonEffect` 定义，1 级 10%、5 级 40%。金钱增收用于内政生产。台服玩家记录了专用技解禁和贡献关联的观测值，完整点数来源、换算及倍率公式仍待验证。 [Capcom 神乐奉纳公告](https://www.4gamer.net/games/150/G015000/20130829008/) · [国技效果及日服月末维护重置公告](https://forum.gamer.com.tw/C.php?bsn=22241&gothis=49388&page=3&snA=1530) · [台服国技观测](https://forum.gamer.com.tw/Co.php?bsn=22241&sn=72939)
- 本机原表核对了 `reward02_battle` 的 403 行、`skillLevel` 的增长曲线、`kokugi` 的 22 行、`kokugiLevel` 的 5 档及 `commonEffect` 对应行。`reward02_battle` 的金钱、玩家经验、技能经验参数值可读，按胜败、攻守和等级选行的原服算法仍待验证。 [奖励表来源](normal-vs-reward-source.json)

### 本服设计

- 普通合战结算每场都处理技能经验。发起方胜败均按自身玩家等级 1–20 选 `reward02_01_00001` 至 `reward02_01_00020`，取第 7 槽给出战编成各已开眼技能，并按 `skillLevel` 与 `changeId` 成长。胜方为发起方时，另用同一行第 8 槽发玩家经验、`reward02_02_00001_01` 第 9 槽发金钱，到账以扣费后剩余容量为限。原表提供数值，选行及资格待验证。被挑战方获原有战绩与胜点，普通合战连胜只记战绩。单场白魂及家宝待验证。
- 普通合战已发动的金钱／技能经验技能按百分比相加后向下取整。国技只读取当场有效的服务端国别数据。存在快照时，按 `kokugiLevel × levelRate` 逐级单精度截断再累积，过滤无效项和其他模式。`kokugi_01010_01`–`01012_01` 经 `commonEffect` 在开场提升三围，`kokugi_01016_01`、`01018_01` 只在各自国家等级达标时允许有对应原表条件的技能判定发动。无快照、快照过期或本地机器人，视为无生效国技。三围生效顺序、完整武具效果及格差边界仍有待验证项。
- 共享记录键为 `("national_kokugi_v1", "active")`。写入方提供 `start`、`end`（UTC Unix 秒，左闭右开）及 `countries[<country>].levelRate/kokugiPoint`。VS 事务仅读取该服务端快照，按双方此时存档的国籍选取。国技供纳、运营周期和共享快照的正常生产入口待接，现有本地国力供纳测试账本不会生成该快照。

### 客户端兼容补丁

| 结算字段 | 来源与消费 |
| --- | --- |
| `result.payment` 的金钱／玩家经验／技能经验参数 | **bundle**。`BattleLogManager.cs:744,1007` 解析物品计数，`RewardProcessor.cs:25–32,239,260` 分别更新金钱、玩家经验和忽略技能经验参数，技能存档由服务端成长。`BattleResultManager.cs:875–931`、`vsSetting.cs:1114–1160` 先设置扣费后资源余额，再应用发奖。 |
| `result.skill.<位置>.<1–3>.prevRatio/afterRatio/levelUpCount/changeId` | **bundle**。`BattleLogManager.cs:832–875`、`BattleResultManager.cs:785–804`。无成长的战位补空槽保持下标对齐，成长发到终级时动画只跨过实际升级次数。技能成长后的库存以正常读回为准。 |
| `process` 的 `execCommonEffect`、`changeParam`、`updateTotalParam` 和 `endExecCommonEffect` | **bundle**。`BattleFullTest.cs:305–326` 及 `BattleLogManager.cs:1912–1972`，国技用原表的 `effect_30004_01`–`30006_01` 和既有战报事件。 |
| `result.points.attacker/defender`、`result.record.consecutiveWin` | **bundle**。`BattleLogManager.cs:782–795,1029–1034`。积分沿用原版攻守档和被击败一方的官位加成规则，连胜字段沿用现有战绩。 |

## 验收

普通合战 `battle/executeBattle` 的扣费、奖励、双方战绩和战报收据共用现有事务。同操作重试直接取收据，单次匹配第二个操作会被拒绝，旧收据保持原回包。82 项 VS 定向单测通过，含原表、并发、重试与回滚。客户端待批次回归。

批次实机核对普通播放和简易合战的胜／败页、胜利金钱与玩家经验、失败技能经验条、空战位的技能条对齐、重放及库存读回。国技需先有同一有效期内的可信国家快照，再核对有效国技与其他国家、已过期状态的三围和专用技能条件。
