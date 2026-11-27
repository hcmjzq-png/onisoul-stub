# 普通恶鬼罗刹玩法与验收

2026-11-24：本批补齐物语遭遇入口、原表等级参数和排行／报酬网页重建。本地普通物语前两话使用既有客户端与实例；不新建客户端、数据库或服务，不部署云端。原始数据、客户端实测与本服算法分别标明。

2026-11-27现行补充：PR #143已合并，恶鬼装载真实武具三围及已支持eskill，战报技能槽改1/2/3（库存仍0/1/2），战后skillCount只计玩家阵营，maxAttack取全队攻击总和峰值。恶鬼／大合战保持击破即停，未知武具条件／效果不发动；未称全部武具规则恢复。新行为客户端待批次回归、未部署；[战斗专项](audit-batch2-combat-raids-vs-20261127.md)记录原表和协议来源。

2026-11-27 R10／R08 补强：遭遇 Encount、好友请求 ReceiveRescue 和本人战果 Result 已统一投影，读取时重验双向好友关系；混合履历保留100条、最新数字键0和每遭遇／好友去重为本服策略。旧entry／已击破／逃跑／到期改走 #142 可恢复信封＋原 warning，旧详情按原 OWNERACCEPT 路径回列表；同entry收据和可选 operationId 防重复扣BP。服务端定向回归及原C#消费代码离线探针通过，客户端待批次回归、未部署；[字段与本轮验证](raid-logs-recovery-20261127.md)。

## 本批行为

- 新首领由普通物语真正前进的一步产生。查询、打开面板、确认结束、重复步进均不生成新目标。
- 关卡经 quest_1_index.raidBossEncountId 选择候选池，读取 stepMin/stepMax/encountRatioMin 与 ids/ratio。已有未确认目标（存活、击破或逃跑）时不覆盖；确认后重新累计有效步数。
- 遭遇、物语步数和 operationId 收据在同一次玩家保存中提交；原客户端已有稳定步进标识，重试返回原遭遇。
- 属性按 paramUpType 选择 raidBossLevel.param_*，奖励按 paymentType 选择 payment_*；掉落曲线读 param_d。击破的下次等级读 up_*，逃跑确认读 down_*，由 levelUpType 选择；范围为 1..100。等级进度与击破次数分开保存。
- 旧遭遇保留已存在的 HP 上限，不因升级公式替换而突然改变血条。新遭遇保存 maxHp，列表、详情、战斗日志与战斗引擎使用同一上限。
- 原讨伐主面板仍是 Unity 原生。排行与报酬使用原 Mediator 桥接，网页复用已有美术，保留本／上期、我的名次附近、分页、刷新、滚动和返回游戏。
- 参战记录中的 6:17 PM 是 lastDate 对应的最后攻击时间 18:17（原 PC 加8小时后 ToShortTimeString）；首领倒计时另读 limitDate。

## 原始表与算法边界

raidBossEncount 共52行、raidBossLevel 共100行。导出的两份 JSON 与此前固定原始 TextAsset **字节哈希一致**，不是重新编造的数据：

| 原表 | SHA-256 |
| --- | --- |
| raidBossEncount.json | 3edf945b02c39e536f09e9839eebc1cafc977dbd9dc0094e573e74550892296d |
| raidBossLevel.json | 52b2269f80e1ceff2595e71c5fc965251ee66ac76da96a23cddfc0ff1104c488 |

定位与原表样例见[既有取证](research-331/results/b-adventure/README.md)。此前把这两张表未接入笼统当作缺资源的判断已纠正。

**待验证／本服策略**：原包包含参数，没有原服服务端抽样代码。本服在 stepMin..stepMax 内从 encountRatioMin 线性增加遇敌率、最大步数强制遇敌，按候选相对权重抽取；只累计可插入遭遇的有效步数，已有目标时暂停。成长曲线的值按表内1级与100级端点归一化到该首领原始 min/max 区间，用 Decimal 后截整；这替代了此前按等级直接线性插值的做法，不宣称取回原服公式。

2026-11-24当批入口复用旧本地巡检适配器，其15步免费预览为历史状态。当前正常前两话已改付费探索／真实战斗／发奖，见[系统台账S08](../project-status/README.md#s08-物语与战斗)；不再把旧免费适配器描述成现行入口，也不将窄范围实现扩称全部物语恢复。

## 原PC与入库证据

- 用普通客户端“简易自动”从第一话第一章0步推进，第10步出现 eventType=8、武田信玄 raidBoss1_00082_01，Lv1、HP50000。主城出现恶鬼罗刹提示，原生面板可进入讨伐。没有调用调试生成接口。
- 重放产生该遭遇的原始 operationId：仍是原 entry，不推进首领编号、不再生成目标。
- 普通第一战未击破，HP50000→15960，结算140点、150紫魂；原面板保留残血。第二战击破，HP15960→0，结算700点、150紫魂。MySQL中保存该种首领下次等级2。
- 原生“确认完了”后目标从面板与数据库中消失，未自动续生；累计点数与已得奖励保留。
- 排名页显示实际本日1196点、第一名；切上期显示0记录；返回原面板正常。报酬页显示35档阈值、真实物品名称及数量，原图可见，支持滚动和返回。
- 确认结束后在第一话第五章继续普通“简易自动”，第13步再次从候选池抽到武田信玄，新entry为Lv2、HP/maxHp均66060；由新探索操作产生，非确认续生，原表曲线与等级进度均已读回。
- 原PC再次进入讨伐面板已显示Lv2；报酬页滚动到150万／200万档仍可见正确名称和数量，提示行与表格不重叠。网页关闭后正常返回原面板。
- 批末按检查点撤回两次探索、两战点数／紫魂及临时BP，恢复用户原有Lv3贝格丹娜、20武将／0装备／25建筑与原探索进度。回退读回仅存档版本和首领编号高水位不同，角色历史及此前真实战果未被重置。后续正常行动点随时间恢复仍照常计算。

前批讨伐、双向好友救援、跨角色共享HP、并发重试、35档目标发奖、稳定领奖标识、排名及调试差分回退的实测仍有效。本批未重复这些无关闭环。

## 服务端问题分类

| 分类 | 问题 | 状态 |
| --- | --- | --- |
| 原有逻辑bug R1 | 败战漏发原表 losePoint/loseSoul；未使用本人／好友奖励系数 | 已修，HP／扣费／奖励／收据同事务 |
| 原有协议bug R2 | 战报根混入信封字段，原PC逐项按数字键强转 | 已修；救援收件人数同样返回原生裸映射 |
| 本PR引入缺陷 G1 | 查询与结束确认自动生成同种首领，导致无限续生 | 已修，原PC确认后空目标实测通过 |
| 功能缺口 F1..F5 | 接线、普通遭遇、救援、目标领奖、排名 | 本地既有入口均已补齐；不计作5个历史bug |
| 内部统计 | 胜场／连胜持久化 | 已补；原PC恶鬼分支设置bBossBattle=true，不显示这两项，画面0不作为服务端显示bug |
| 网页兼容 | 旧WebKit不支持 main默认块布局、calc及带尺寸的背景简写 | 本次发现并修正，原PC显示面板与数据正常；不计服务端bug |

不再使用“13类已修、剩余0”等混合统计。原有服务端bug2类已修；本PR额外引入的自动续生缺陷1类已修。本批原表接入和网页重建属于功能补齐。

## 缺资源与网页美术

已有源图与客户端请求404分别记录，不能混为“缺资源包”。

- 已复用 mypageRanking.tga、raidBoss.tga、RewardMenu.tga 的木纹面板、金边、标题底图、按钮和物品框；构建器验证三份源图哈希并记录裁切框，源图不进入Git。
- 目标报酬涉及的图标中，11个使用匹配名称的原图，84个缺单件源图的图标（包含各国奖励映射）使用兼容物品框，名称／数量照实显示，不阻塞界面。
- ItemsTableAccessor 的 assets/item/CRC32/CRC32.png 路径已复用，原图与兼容图均发布到原路径。网页仍是重建版，未称为找回原版HTML。
- 本批网关见13个唯一404 URL：3 BGM、1角色贴图、7物品贴图、1任务资源、1技能牌资源；均为原生资源请求，不阻塞本次流程。新网页、样式、脚本与兼容图片均200。此数是本批观测，不与前批10或历史61未经去重相加，不计服务端bug。
- 首领珍宝已由#143删除固定series08_01001回退，按jewelReward→reward02_battle→启用的item08/category=jewel查池。99个非空引用存在，97池含家宝、2池仅item16，另5池混item04；只抽合法家宝，空／缺／无家宝池不造奖励。均匀抽取及既有等级掉落曲线仍为本服策略，原服精确分布待验证。

## 回包字段来源

| 接口／内容 | 字段 | 来源 |
| --- | --- | --- |
| quest/executeQuestEx 遭遇 | eventInfo.eventType=8/eventScript；encountInfo.monsterId/monsterLevel/entry.owner/index | bundle：QuestAreaTableAccessor.EventType、QuestScriptCommand.onEventRaidBoss、PluginQuestStepHelper.OnEnountRaidboss |
| getRaidBossEntries | now、player、friend、score、normScore、rank；无目标player={} | bundle：RaidBossScene.createList、RaidBossList.createBossList的hash.Count判断 |
| 目标 | ownerInfo、entry.owner/index、raidBossInfo.id/hp/maxHp/level/limitDate/status | bundle：RaidBoss.setUp、RaidBossMonsterInfo.setBoss |
| getRaidBossDetail | now、ownerInfo、playersInfo、raidBossInfo；参战者playerId/name/avatar/grade/attackCount/totalDamage/lastDate | bundle：RaidBossBattleInfoList、RaidBossBattleInfo.setUp |
| executeBattle | log、information、process、result.payment/point/record/skill/bonus | bundle：原战斗播放器；战斗公式仍为明确本服实现 |
| 日志／救援 | 数字键战报；好友收件人数裸表 | bundle：mypageRasetsuLog、RaidBossScene.helpAppeal |
| 目标领奖 | raidBossPoint.level/status；progress/rewards/toInbox/characters/equips | bundle：RaidBossNorm.receiveNorm；operationId是已注明的本服客户端扩展 |
| 排名 | brief/rank/score/lastRank、entries/myRecord/rankers | bundle：HTMLRankingMediator及RaidBoss/National子类 |

localRaidV1 中 levels/search/maxHp、收据和排名事件为本服存储；不新增原版客户端必须识别的字段。

## 测试与安装

本批整套发现1068项，合计1009通过、59跳过。受限环境首次出现2个失败及29个错误（30个测试方法，含子用例），均为禁止回环socket或临时文件重命名的权限错误；仅这些方法在获准环境重跑30项全部通过，未重复已通过检查。[59项逐项清单](raid-skipped-tests-20261124.md)保持分类：35项MySQL集成、9项输入路径、4项UnityPy、11项可选Portal。跳过不计通过。

服务端变更、追加原表清单和网页均进入同一PR。原表由运营者原包导出；网页美术用 `tools/build_raid_web_assets.py --art <art-dir> --tables <table-dir> --output <web-client-dir>` 重建，使用现有带Pillow的媒体工具环境。安装前备份运行目录，本地启动方式及已有叠加资源保留，不覆盖其他任务的main.py。客户端领奖GUID补丁仍只修改原3个方法，其余方法保持原样。
