# S10 攻城战接入与验收

## 原版客户端与表

- `PoliticButton.goSiegeBrief` → `siegeBriefMenu` → `vsSetting_Siege` → `vsBattle`，战斗结束由 `BattleSkipBtn.onFinishBattle` 返回战况。报名读取攻守编队第 0 槽主将，战况面板在可视第 4 槽显示主将。
- `vsSetting_SiegeResouceWindow` 与 `vsSetting_SiegeResource` 读取 `siege_bet_rate` 的投入步长和上限，将粮食、木材、铁矿折算为初始战斗力。每次出击按 `battleCost` 第 3 类主将品阶／等级档扣资源。该链路无独立行动点扣项。原客户端允许最多 20 连胜后缴交。
- `NormRewardWindow` 读取 `siegeBattlePoint` 的 1 起始档位和状态，通过 `receiveEventsTrophy` 领取。目标档位取 `siegeBattle_trophy`，奖品以 `clearReward` 引用 `reward06_trophy`。战斗技能语境为模式 3。
- PS3 原场景 `67a3ff8f732d3d5eb063cb1825c0d2c9`、`840cd6afcb8eb35947fc678aea3d9d19` 和简报预制件 `a4bd99d05d6cbafa8617c05990d7b17c` 由转换脚本校验 SHA-256，保留场景对象标识并按 PC 序列化类型重绑。

## 联网考据与分支对照

- **日服公告**。卡普空 2013 年 8 月战期分三日，公布了个人排行的 G6 继承武将奖励。2014 年卡普空公告确认攻城战可获得黑魂。日服 Wiki（`oni-soul.wikiru.jp`）和会员站（`members.oni-soul.jp`）原页及所检索的存档未能读取，公告以转载及巴哈营运汇整交叉核对。[Gamer 日服排期和排行奖](https://www.gamer.ne.jp/news/201308220014/) · [4Gamer 卡普空公告](https://www.4gamer.net/games/150/G015000/20140522102/) · [巴哈营运汇整](https://forum.gamer.com.tw/C.php?bsn=22241&gothis=49388&page=3&snA=1530)
- **场景面板**。临时核对的历史截图可见五张武将卡、右侧主将、战兵粮与攻防智合计，大手门／外濠／搦手门三栏各有参战入口、双方数值与进度条，战斗后显示连胜与战斗力变化。分支复用简报和战况场景，投影三场分数、比例、剩余时间、可视主将槽及战斗力。历史截图覆盖战况局部，简报、榜单、目标弹窗与桥接页的完整画面仍待 PC 核对。巴哈流程帖正文直连受限，文字用检索收录，截图用同期玩法的攻略转载图核对，图片仅存临时目录。[巴哈流程帖](https://forum.gamer.com.tw/C.php?bsn=22241&snA=4963) · [编队截图](https://images.yeyoucdn.com/2014/gwz/2014/08/12/gc04.jpg) · [三处战场截图](https://images.yeyoucdn.com/2014/gwz/2014/08/12/gc05.jpg) · [战败清零截图](https://images.yeyoucdn.com/2014/gwz/2014/08/12/gc06.jpg) · [连胜与缴交截图](https://images.yeyoucdn.com/2014/gwz/2014/08/12/gc07.jpg)
- **点数、费用与胜负**。台服玩家记录选场后投入资源，连胜增加未缴交战斗力，败则清零，主动缴交才计入该场，20 连胜强制结束本轮。国对国比赛轮转三日，每日三场取两胜，总战果关联国力。分支保留原表投入换算和每战主将资源费，无独立行动点扣减。三场共用单日时间窗、按场次累计最多 20 次出击、胜场战斗力加 1 并即时入分、按三场总分判胜，均为本服训练规则。缴交在本服发黑魂并记录日志，已经计入的分数在战败后保留。原服精确连胜倍率、费用档历史差异及国力公式待核验。[巴哈攻城规则](https://forum.gamer.com.tw/C.php?bsn=22241&snA=4505) · [巴哈流程帖](https://forum.gamer.com.tw/C.php?bsn=22241&snA=4963) · [历史流程图文](https://gwz.yeyou.com/news/08122014/151510978.shtml)
- **目标和活动奖**。巴哈营运汇整记载 2013 年 6 月日服档导入攻城目标奖励，后续指南记载有进攻胜利目标。分支按胜场推进，读取所用客户端原表的目标门槛和奖品引用，经通用库存与满仓入箱链路领取。历史公告只能交叉确认目标奖机制，逐档复核以客户端原表为准。原服另有缴交黑魂、同国好友参战入箱和历史个人排行奖。分支缴交黑魂等于当轮战斗力，期末黑魂按个人计分乘以胜方 2 倍／其他 1 倍，无好友分发及历史排位奖池，均属本服范围。[巴哈营运汇整](https://forum.gamer.com.tw/C.php?bsn=22241&gothis=49388&page=3&snA=1530) · [巴哈新手指南](https://forum.gamer.com.tw/Co.php?bsn=22241&sn=4031)

## 本服设计与 PC 兼容补丁

- **本服设计**。仅 `local-test` 注册。按国家表固定分组，默认开放三小时、另留一天结算窗口。玩家用自己的攻城编队，对手为按其武将卡生成的缩减版训练守备。原服按国力配对、本人主将加同国援军的真人编组仍待恢复。战况、出击费、战术、战报、积分和奖品走既有事务；满仓发完整包裹。目标领奖按每次点击的标识保存回包。[日服编队报道](https://www.inside-games.jp/article/2012/12/20/62411.html) · [巴哈流程帖](https://forum.gamer.com.tw/C.php?bsn=22241&snA=4963)
- **PC 兼容补丁**。跳过缺包的首入公告，刷新原控件并传递一次性凭据，绑定服务端授予的对手、投入、战斗和缴交。转换简报时移除主机专用的对阵窗口脚本，PC 对阵与战果通过手写 HTML 桥接页承接。战报复用现有 VS 序列化，以攻城编队和模式 3 出击。

## 定向验证

- `python -m pytest -q tests/test_local_siege.py` 首轮通过两项，覆盖报名、投入及费用、出击和并发重放、计分排行、期末结算、满仓入箱及发奖失败回滚。合入主线后目标领奖仍调用已迁移的凭据校验，改用共用 `duel_operation` 后，目标领奖单例重跑通过。三项均使用内存状态和表夹具。
- 本轮仅核对静态资料与工作树，既有测试端与云端未操作。前次验收附记已乱码，仅凭现存文字无法复原其执行结果。攻城原 PC 点击、画面及重登读回待批次回归。

## 实机验收待批次回归

并发窗口结束后，使用既有 `local-test`。按 `tools/dump_siege_layout.ps1` 的 `-Console` 区分 PS3 和 PC 类型布局，用 `tools/port_ps3_siege.py` 生成场景包，用 `tools/build_siege_client.py` 生成 PC 覆盖包。按既有本地资源备份和回退流程安装后，使用 `python tools/local_siege_schedule.py --config <private-profiles.json> --hours 3` 开场。[本机开发与云端服务](../remote-development.md)

用原 PC 从主城入口打开简报，核对攻守主将、三处战场和剩余时间。选场投入后核对资源扣减、兵力、原生战报及回场状态。继续验证连胜、战败、缴交前后计分、目标奖／满仓入箱、期末结算和重登读回，记录实际点击、画面、存档变化和与本页规则的分歧。
