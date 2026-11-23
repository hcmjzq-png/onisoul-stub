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

## 测试工作台

在现有本地测试服正常登录后，从仓库根目录运行 `powershell -File tools/start_local_raid_debug.ps1`。默认打开「测试工作台」，其他独立操作在「单项工具」。工作台显示接下来在原 PC 要点哪里、准备前与当前数据、以及是否收到本轮客户端请求。

- **抽卡扣费与发卡**。选好魂色和抽数，点「准备这轮」。从原 PC 城下町打开鬼签，按工作台显示的卡池和次数抽。工具对照应扣魂数、实际余额和存档中已发的武将。经本地客户端入口收到的结算 ID 与当前快照一致时显示「已收到原客户端结算」。回城后可恢复到抽卡前重跑，或还原到准备前。实测原 PC 单抽得到长门广益（B），紫魂 100→0、武将 19→20。恢复抽前读回紫魂 100 且本轮发卡归零，还原后为 168 紫魂与 19 张武将。
- **合战退场**。点「准备退场测试」开启本地场次、报名并选战场 1。原 PC 从编成回城可见活动入口。点「退出本场」后再从编成回城，工作台先显示存档退场，观察到活动刷新且无再次报名请求后显示「原客户端退场已核对」。仅存在单一有效角色会话时自动归属活动刷新。多人时显示存档结果，入口显示由原 PC 复核。实测西军战场 1→未报名、活动入口隐藏，恢复按钮读回西军战场 1，验收后关闭测试场。活动地图仍缺首次参战脚本。

## 本地桌面工具的恶鬼出战场景

在现有本地测试端正常登录，从仓库根目录执行 `powershell -File tools/start_local_raid_debug.ps1`，或在资源管理器中右键该脚本，选择「使用 PowerShell 运行」。选中本地角色后按以下顺序操作。

1. 点「准备恶鬼」。工具调用 `debug/debugCreateRaidBossWork`，Stub 保存调试前状态，准备满血 Lv.1 贝格丹娜，并补足恶鬼点。
2. 关闭游戏里已打开的恶鬼面板，再从主城打开「恶鬼罗刹」，选择贝格丹娜，点「合战开始」。工具自动显示战前与当前生命、恶鬼点、最近一场累计伤害和结果。
3. 关闭战果并回到「城下町」，点「恢复战前」后重新打开「恶鬼罗刹」重跑。工具重新分配遭遇编号，避免复用旧结算。技能、暴击等随机过程仍由正常战斗决定。客户端右上角的恶鬼点可能保留旧值，右键黑色页头选 `Reload`，再进主城即可读回存档值。
4. 测完点「还原原状态」。工具恢复测试前的恶鬼条目、点数，以及本场实际结算的战技消耗和奖励。快照保存在本地库，关闭工具后仍可重新打开恢复。同一轮内请在该场景中完成测试，避开其他消耗恶鬼点或改动同一结算资源的操作。

原客户端 `WebApiClient.debugCreateRaidBoss` 发送 `token`、`monsterId` 和 `options: {rescue: false}`。原生菜单触发位置和原服回包仍待验证。桌面工具用当前角色的有效会话通过本地代理发送该请求。Stub 仅在本地已安装普通恶鬼处理器的运行版本启用这条路由，当前支持贝格丹娜与关闭救援。满血和补足恶鬼点是本地场景规则，同一场景的请求重试保留原快照和条目。原 PC 通过 `battle/getRaidBossEntries`、`battle/getRaidBossDetail` 与 `battle/executeBattle` 读取、出战和结算。工具从同一份存档读取中文状态及战果。

本机验收用原 PC 完成两次出战。编号 17 的首次战斗将恶鬼生命从 50,000 降至 14,960，点数由 100 降至 80。恢复后编号 19 再次从 50,000 开始，讨伐成功，累计伤害 63,338，实际扣除剩余生命 50,000。两个 `battle/executeBattle` 均为 HTTP 200、`succeeded: true`，各消耗 20 点。关闭并重开工具后读回胜利与原始快照。还原后数据库读到原恶鬼条目、100 点、原有结算记录，讨伐点由 600 恢复至 300，紫魂由 318 恢复至 168。两项回归覆盖新遭遇编号、消耗与奖励恢复，以及同一战技数量被别处更改时保留存档和快照。

接入原生路由后的验收中，工具点击「准备恶鬼」收到 HTTP 200 与 `succeeded: true`，原 PC 读到新条目 22，生命 50,000。重复有效请求沿用条目 22，无会话和开启救援的请求被拒绝。原 PC 完成讨伐，客户端和工具均显示累计伤害 63,338，恶鬼点 100→80，客户端显示获得 150 紫魂和 300 讨伐点。点击「还原原状态」后，存档读回条目 21、100 恶鬼点、168 紫魂和 300 讨伐点，本轮结算已撤回。三项恶鬼回归通过。

## 本地桌面工具的鬼签抽卡场景

在同一工具窗口选「测试工作台 → 抽卡扣费与发卡」。选择卡池和抽数后点「准备这轮」，原余额留在本地快照中，当前余额按本笔抽数设置。原 PC 的连抽按钮按魂余额和武将栏空位决定抽数。从主城打开「鬼签」，选择准备好的魂色及抽数，工作台显示魂余额前后值、扣除数量、武将中文名、稀有度和数量。

完成后关闭鬼签结果并回到主城。点「恢复抽前」会收回本轮发到武将栏的卡并恢复测试余额，可重新抽同一池。点「还原原状态」会恢复该颜色原余额并结束场景。若发放的武将已被改动、转移、保护或编入队伍，或者同色魂已被别的操作改动，工具保留存档和快照。

卡池编号、魂色和单抽费用读取 `lottery`，工具按本地 `onoff_table` 显示紫、赤、绿、黄、黑五种。发卡使用现有武将记录结构。奖品是从原武将表选出的本地样本，正式奖池、概率、保底和溢出入箱规则待验证。本地场景每次准备一笔抽卡，同一笔同参数重试复用结算；关闭结果后再恢复并重跑。服务端与工具在同一事务内保存场景、扣魂和发卡结果。

本地 PC 缺少 `onikuji` 和 `onikujiAssets`。使用 [鬼签场景转换器](../../tools/port_ps3_lottery_scene.py) 将本机归档中的两个原 PS3 包转换成 PC UnityWeb，沿用本地 PC 共享资源。`onikuji` 与 `onikujiMaster` 的菜单数组需要 PC 序列化布局。转换移除 PC 程序集中缺失的 PS3 奖品说明页组件，并用已有 PC 着色器兼容四个后处理着色器。运行 `python -m tools.port_ps3_lottery_scene --help` 可查看参数，布局 JSON 可由 [既有布局提取器](../../tools/dump_legacy_unity_layout.cs) 从对应程序集生成，PC 参考包用现有 `quest`、`globalAssets` 和原版 `app.unity3d`。

重建产物与本地已安装的文件一致。`05b174548f97aa098bd8659482d2b2db` 的 SHA-256 为 `d9e547c6633cd2a0ac07e62147ed1256e3fc75e2472df141c4281fedd81114aa`，`4e70b111df605cff46bdd3d6f775c150` 为 `b35b2463a554e4608b03cdfd994d71cc1c7b1695a2b7568e37183dcc57e22d4f`。回退时移走这两个本轮新增的包并重载本地 PC；Stub 端回退本地注册调用与处理器文件。

本机用原 PC 的「紫魂鬼签 → 抽 1 次」完成两笔结算，`politic/lottery/lot` 都返回 HTTP 200 和 `succeeded: true`。第一次工具显示前田豪姬（C），紫魂 100→0，PC 武将数 19→20。点「恢复抽前」后，在撤下临时诊断主包的原 PC 上重新读到 100 紫魂和 19 张武将，再抽得长门广益（B），扣除 100 紫魂，结算 ID 不同。PC 显示消费与持有数更新，两次均未观察到完整的抽签动画或结果弹窗，武将明细由工具展示。点「还原原状态」后，本地存档读回紫魂 168、武将 19、调试场景结束。三项抽卡回归和两项恶鬼恢复回归通过。

## 补发测试物品

在同一工具打开「补发物品」，选药品、魂或城下町资源，填写正整数数量并点击补发。工具展示补发前、补发后与当前库存。点击「撤回本次补发」会恢复这批物品的原库存；涉及的库存已有其他变化时保留存档与记录。

`debug/addItems` 使用客户端 `ids` 物品 ID 到数量映射，复用存档中的生产奖励发放逻辑，仅允许本地已登录角色。当前发放范围是有已安装名称的药品、七色魂及四种城下町资源。使用同一补发记录时，相同请求只生效一次。正常登录会话经本地代理调用返回 HTTP 200 和 `succeeded: true`；无会话被拒绝。原 PC 仓库「道具 → 回复」显示恶鬼中回复药 9 瓶，撤回后重新打开显示 7 瓶。测试未消费药品。

## 物语进度

「物语进度」页的「读取主线完成标记」会按游戏存档列出每部主线和章节状态，标题来自原 `quest_1_index` 和 `quest_1_indexMessage`。`QuestDataCache.cacheCompleteFlags` 的普通与调试分支将同一形状的 Hashtable 交给章节缓存。本地 `debug/debugGetQuestCompleteFlags` 转交现有 `quest/getQuestCompleteFlags`，保留裸映射，适用已安装巡检内容的本地测试端与登录角色。

本地 HTTP 对正常接口及调试接口同时读取该角色，均为 HTTP 200，九部主线的章节标记一致。工具读到新手教学篇第一章已完成、领内巡检篇各章暂无完成标记。调试请求无会话时被拒绝。

点击「准备主线进度」会调用 `debug/debugOpenQuest`，由原有 `quest/openQuest` 判断是否需要新建主线记录，并刷新中文章节表。当前测试角色已初始化，工具显示无需新建，未改写已有章节进度。

原 PC 检查使用 `python -m tools.build_local_native_debug --quest-routes-only`，只让 `QuestDataCache` 的两处调用走客户端内置的调试分支。原 PC 在本地从「物语 → 鬼物语」打开领内巡检的五章列表。代理捕获 `debug/debugOpenQuest` 和 `debug/debugGetQuestCompleteFlags` 的 `story` 请求均为 HTTP 200，开启返回 `addWork: false`，完成标记返回九部。验证后恢复本地客户端原包，工具保留两个按钮。原包 SHA-256 为 `46e2e9149ea50134326e0459288c1c77097fbd262bedc6185f3e7f7559ecf39b`。

### 临时放行领内巡检篇

在「物语进度」页选择第一或第二话及第 1–10 章，点「放行到此处」。重新进入原客户端物语，可以正常选择目标，沿用目标已有的探索进度。工具写入的入口标记显示为「调试放行」。点「撤销放行」只移走临时位置，已经通过正常探索保存的进度继续保留。

`QuestStoryAreaSelector.OnGUI` 发送所选 `area`，`QuestStorySelector.OnGUI` 选择话数时发送 `area: 10`，回调刷新完成标记和章节。`QuestTypeSelector` 的「open random Quest」发送主线 `questId: 1, chapter: 2, area: 1`。原服实际推进与回包规则待验证。本地使用前序解锁条件实现临时放行，只有选中话数的前序章显示放行，正常通关、奖励和物语点继续由既有业务处理。

本地安装包通过 `python -m tools.build_local_native_debug --quest-flags-only --source <app-input> --source-sha256 <sha256> --output <app-output>` 构建。该选项仅让 `QuestDataCache.cacheCompleteFlags` 走原有调试请求，城下町内政任务读取真实的 `quest/getQuestCompleteFlags` 和 `quest/getQuestProgress`。安装后的 SHA-256 为 `a3475b86d6a4fdcd0674990c476228c3fe8db91762f632bc9a480dfc4a0b6dba`。回退时恢复安装前备份的包，重新加载本地 PC，Stub 回退本轮的物语调试模块和鉴权注册。

本地测试选择第二话第三章，`debug/forceProgressQuest` 返回 HTTP 200 和 `succeeded: true`。原 PC 读取调试标记，选择第二话第三章，打开出阵确认时仍为 0/15，物语点为 40。初次用正常完成标记承载放行时，回城误发 `politic/mission/changeState` 并出现「联机中断(1)」。隔离为原生调试标记接口后重跑，放行期间正常回城，内政读取第一话未完成，工具仍显示调试放行。撤销后工具回读真实完成标记，验收时未出阵。七项物语调试回归通过。

## 生产计时

在原客户端开工后，打开工具的「生产计时」页，点击「当前生产立即到期」。工具显示建筑、地图坐标和前后到期时间。重新进入原客户端城下町后可正常收获。收获前可恢复原计时。已有生产被收获、取消或重新安排后，恢复会保留当前存档和本次记录，可以用「保留当前状态并结束」关闭记录。

`PoliticDebugMenu.OnGUI` 的 `AccelerateProduce` 发送 `debug/debugAccelerateProduceTask`，请求只含 `token`，回调无字段读取。原服的加速秒数及范围待验证。本地策略仅处理城下町有结算计划、仍在倒计时的生产，同时更新任务和结算计划的到期时间。加速无需消耗朱魂币、内政点或原料，到期后的收获按正常游戏规则处理。

本地原 PC 开工田地 `(12, 20)` 的 15 分钟配方。工具将 `21:30:02` 改为 `21:15:21`，重新进城后看到收获图标。点击恢复后，原 PC 的 `politic/map/getMapData` 读回 `21:30:02`，收获图标消失。经代理带会话调用调试接口返回 HTTP 200 与 `succeeded: true`，同一批次计时不变；无会话被拒绝。验收任务已清理、10 金已退回，内政点已自然恢复。三项生产计时回归通过。

## 装备生成

在工具的「装备生成」页选择装备，可直接用默认值生成，也可填写品阶、等级、基础与追加三维，以及六个技能槽和对应习得品阶。生成后可查看实际属性和装备栏数量变化。撤回只删除本次生成且未变化的装备，装备在编队中或已受保护时保留存档与记录。「保留装备并结束」可结束当前记录。

原客户端 `DebugMakeEquipMenu.OnGUI` 发送 `baseId`、`status`、`skills`。默认按钮传两个空映射，自定义状态以数字字符串传递，技能以 1–6 的槽位映射保存 `id`、`learning`。本地名称使用原 `item16Message` 和 `equipSkillMessage`。默认 G1 Lv.1，基础三维取原表下限。原服的随机范围、默认技能和成功回包待验证。装备读取走 `common/getEquips`，装备容量和编队引用复用现有业务。相同请求在活动记录内重试沿用同一件，撤回后保留实例编号高水位。

工具生成后，原 PC 从「编成 → 装备」查看。系统原有 `equip` 开关关闭时会提示「此功能尚未开放」。本地构建 `python -m tools.build_local_native_debug --equip-stock-only --source <app-input> --source-sha256 <sha256> --output <app-output>` 仅让原 `DeckScene.changeEquipmentFromButton` 打开装备标签。安装后的 SHA-256 为 `8e02f0e0ec5c6bd294f90dcbe2a3a79a0fdd45149cb41dbcb0e063824ba65a90`。回退时恢复这一轮的安装前备份，再重载本地 PC。

原 PC 实测生成结城之刀 G1 Lv.1 并选择任运猛击，`debug/debugCreateEquip` 返回 HTTP 200 和 `succeeded: true`。无会话被拒绝，同参数重试后装备仍为一件。原 PC 的 `common/getEquips` 读到本次记录，装备栏显示 `1/100`、攻击 500、防御 0、知略 0 和任运猛击。关闭并重新打开工具后，属性、技能与撤回按钮仍在。点击撤回并重开原 PC 编成，装备栏显示 `0/100`。原卡图 `equip/a61f1f25d73cca9b13a18136c4e0d014.unity3d` 返回 404，原 PC 卡面显示「读取中」，装备名称、属性与技能照常显示。四项装备回归通过。

## 武将生成

在工具的「武将生成」页按名字或原编号搜索。可调整品阶、等级、基础和追加三维，以及三个技能槽和对应习得品阶。生成后，从原客户端城下町重新进入「编成 → 武将」，检查姓名、属性、技能和数量。点击「撤回本件」可撤回仍在武将栏且未改动的本次生成记录。已保护、已编队、设为头像或已移入仓库时保留存档，可用「保留武将并结束」结束记录。

原 `DebugMakeCharacterMenu.OnGUI` 发出数字字符串的 `status`，技能写入 1–3 槽的 `id/learning`。原 `CharacterStatus` 对正常武将档案使用数字字段和技能明细。本地复用正常武将初始化、等级表、装备生成的事务和撤回检查。客户端原菜单的回包仅能确认调用及回调，原服的默认技能和生成规则待验证。撤回后的武将实例编号继续保留，后续鬼签发卡跳过已退役编号。

原 PC 验收生成前田豪姬 G1 Lv.1，将攻击设为 555，技能设为太刀攻击【壹】。工具调用 `debug/debugCreateCharacter` 返回 HTTP 200 和 `succeeded: true`。无会话被拒绝，同参数重试沿用实例 20，武将栏保持 20 张。原 PC 的 `common/getCharacters` 读到该实例，编成显示卡图、攻击 555、防御 465、知略 225 和技能名。撤回并返回后重新打开编成，武将栏回到 19 张。对照前后原始回包，其他武将档案和编队一致。武将、装备和鬼签共 11 项回归通过。

## 接入进度

[客户端契约清单](api_contract.tsv) 有 33 条 `debug/*`。本地工具有 21 条可用业务接口，含天下割据战退场。两条登录接口已有密钥保护的服务端实现，常规本地配置关闭。另有 10 条业务依赖待接入。鬼签抽卡走正常的 `politic/lottery/lot`。

此前验收的 9 条为 `debug/setQuestStep`、`debug/addItems`、`debug/debugGetQuestCompleteFlags`、`debug/debugOpenQuest`、`debug/debugAccelerateProduceTask`、`debug/debugCreateRaidBossWork`、`debug/forceProgressQuest`、`debug/debugCreateEquip`、`debug/debugCreateCharacter`。

### 更多调试

在工具中选择当前角色，打开「更多调试 → 操作与回退」，选择操作并确认。执行后重新打开原 PC 的对应页面，从正常业务接口读回。工具显示操作结果，可选择「回退本次」或「保留修改」。回退只更改本次涉及的字段。若客户端之后改动了同一字段，回退保留当前存档和记录。正在进行的操作结束后才可执行下一项。「其余接口状态」页显示哪些游戏业务尚未接入。

以下短名均使用 `debug/` 前缀。请求参数和响应字段来自原版 `WebApiClient` 及下表列出的消费者（bundle）。表中处理范围是本地测试规则，原服状态转换待验证。未观察到读取字段的回调仅返回通用成功信封。

| 接口 | 本地操作与验收 | 原客户端证据 |
| --- | --- | --- |
| `debugAddBuildingExp` | 25 座未满级建筑累计经验 780→1155→780，走正常地图读取 | `WebApiClient.debug_AddBuildingExp` 传入 `buildingExp`，原按钮取 `int.MaxValue` |
| `debugGradeUpBuildings` | 仓库中有唯一后继且空闲的建筑升一阶。升阶、回退已用单测覆盖，本机请求成功，当前角色仓库无合格建筑 | 原 `WebApiClient.debug_GradeUpBuildings` 仅传 `token`，后继复用建筑表 |
| `clearBuildings` | 正常地图建筑 25→1→25，保留城池与运行中的建筑 | `PoliticDebugMenu.requestClearBuilding` |
| `debugIncreasePlayerLevel` | 领主等级 4→5→4，走正常角色状态读取，沿用任务解锁规则 | `PoliticDebugMenu.OnGUI` 读取 `kokudaka` |
| `debugDeleteAllCharacter` | 在调试工具执行清理与回退，原 PC 从城下町重新进入编成后显示 19/400→12/400→19/400，编队五个站位和三维合计一致。保留头像、编队与锁定卡片 | `PoliticDebugMenu.OnGUI` 读取 `enable` |
| `debugDeleteAllEquip` | 生成一件临时装备后，正常装备栏 1→0→1，随后撤回临时装备 | `WebApiClient.debug_DelteAllEquip` |
| `resetQuest` | 巡检从第一章第四区 15 步→第一章第一区 0 步→第一章第四区 15 步 | `QuestTypeSelector.OnGUI` |
| `forceCompleteQuest` | 正常读取巡检前两章完成标志，0→1→0，无通关奖励 | `WebApiClient.forceCompleteQuest` 使用 `questType`、`questId` |
| `debugCreateQuestEncount` | 正常遭遇查询读回第二章第二区首领，回退后清除。自定义首领属性待接入 | `BattleLogManager.getParameterFromServerForDebug` 读取 `encountId` |
| `forceFeedbackFriendOffer` | 当前角色仅能处理收到的申请，两端记录事务提交和回退。通过双账号状态单测，当前本机角色无待处理申请 | `WebApiClient.debug_forceFeedbackFriendOffer` 使用 `sendPlayerId`、`receivePlayerId`、`reply` |
| `addCollections` | 正常收藏查询读到宝玉件数 0→3→0，领奖待接入 | `mypage.debugAddColections` 发送系列内的序号映射，`mypageCollectionSeriesParam.setup` 读取 `items`、`payableCount`、`receiveCount` |

### 登录与业务依赖

| 接口 | 状态 |
| --- | --- |
| `debugLogin`、`devLogin` | 已有后端实现，常规本地配置未启用调试密钥 |
| `debugLoginCog` | 缺 Cog 认证服务 |
| `clearLastMigrateTime` | 缺正常移籍写入和可读冷却记录 |
| `debugRentalNavigatorBarelyExpiration` | 缺军师租赁和到期记录 |
| `debugResetCreditStepCount` | 缺付费卡包购买阶次记录 |
| `debugRankingNationalPowerAddScoreWithSwitch`、`dedicate`、`resetDedication` | 排行组件尚未连到本地共享供纳账本和现行期次 |
| `forceProgressGiganticChain`、`forceProgressGiganticPhase` | 缺当前运行的大合战实例、连锁和阶段更新 |
| `resetPlayer` | 缺按同一角色身份处理跨账号和共享活动引用的完整重置事务 |

### 天下割据战状态

「更多调试 → 合战状态」可开启一个 30 分钟的本地测试场。回原 PC 城下町会刷新活动并自动报名，工具可读当前阵营及已选战场。结束测试场会从普通活动查询撤下场次，保留该场报名和选场日志。

| 正常接口 | 客户端证据（bundle）和本地状态 |
| --- | --- |
| `common/getEventStatuses` | `TurfWarBriefCache.setup` 及计时方法读取 `status`、`closeWarTime`、`endWarTime`、`updateTime`、`resultCloseTime`。本地时间来自测试场声明，各结束字段使用同一末端时间，原服排期规则待验证 |
| `turfWar/getWarSituation` | `TurfWarBriefCache.setup` 读取 `selfBelong.team` 和 `selfBelong.battlefield`，取值来自当前场次日志。三处战场及首日规则取原表 `turf_war_battlefield`，分数为零和优势为均衡属于本地报名场的初始状态 |
| `turfWar/entryWar` | 原 PC 读取到活动开放且未报名时自动调用，消费 `team`。本地按国籍查测试阵营表，东西相间分配是本地规则，原服分组待验证 |
| `turfWar/entryBattlefield` | `TurfWarWorldMap.onEntryBattlefield` 提交原表战场 ID。报名和选场共用持久日志，相同选择重试沿用原记录 |

原 PC 城下町显示「天下割据战 举行中」，随后自动发送 `turfWar/entryWar`，读回西军。点击活动图标后，首次参战的 `PoliticFSMTurfWarFirst` 请求 `scr2_000004_01`，本地未找到对应 PC 包，`scr/3aa5d48362f476c6602557d5270f117c.unity3d` 返回 404。通过现有本地代理调用正常选场接口后，战况的 `selfBelong.battlefield` 从 `none` 变为 `battlefield_0000101`，工具显示西军、战场 1，活动日志记录报名和选场，角色存档比对一致。测试场已关闭，原客户端选场界面仍待验收。

### 天下割据战退场

在「更多调试 → 合战状态」选择「退出本场」。当前测试场内可以点「恢复退场前」，恢复该角色的阵营和所选战场。普通战况在退场时返回未参战，工具会保留可恢复的阵营与战场。

`WebApiClient.debug_withdrawTurfWar` 仅传 `token`（bundle），未发现原服回包字段，回包细节待验证。本地返回通用成功信封。原 PC 的 `TurfWarBriefCache.setup` 从活动状态读到 `open` 且从战况读到 `team=none` 时会自动报名。本地退场后仅从该角色的 `common/getEventStatuses` 移除本场，仍带旧状态的报名请求得到 `team=none`。退场和恢复都追加到同一活动日志，恢复按当前场次、角色及同一条退场记录校验。

本地实测从原 PC 自动报名加入西军，经普通选场接口选择战场 1。工具退场返回 HTTP 200 和 `succeeded=true`。原 PC 回城后活动图标消失，代理记录到活动刷新，未发出新的报名请求。向普通报名接口重发旧请求得到 `team=none`，日志无新增报名。恢复后普通活动和战况接口读回开放、西军、战场 1。验收场已关闭。
