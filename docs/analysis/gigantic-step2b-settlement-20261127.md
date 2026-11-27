# Item #42：巨恶期末结算（第二步-B）

基线 `71c8567`；本分支仅服务端、只读原表、测试和契约／状态记录，未合并、未部署，**客户端待批次回归**。没有操作本地运行目录或数据库，没有修改客户端、Unity资产、Portal或大炮玩法。

## 原始依据与只读接入

核对审计记忆第3–4节及第6节第二步；原始提取表记为 OT，安装表记为 T，2014反编译代码记为 PC。运行代码和测试不依赖上述机器的绝对路径。

- PC `HTMLRankingMediator_GiganticRaidBoss.cs`／`HTMLRankingMediator_GiganticMaxDamage.cs` 使用 `Region.Prefecture`；`HTMLRankingMediator.cs` 消费登录角色国家。个人贡献及最大伤害按报名本国排名，忽略请求伪造的国家范围。
- PC `HTMLRankingMediator_GiganticPoint.cs:95` 读取 `countryId`，国家行保留 `country` 并新增同值 `countryId`。
- PC `GiganticRaidBossResultRenderer.cs:30–37` 将 `gainRatio` 当国力百分比；`:102–124` 要求幸运列表为数值字符串键、字符串姓名值。结果读取没有期末领取RPC。
- OT current／next 各 **123行**，两版均含贡献11档及最大伤害5档；只冻结这16个奖励引用及对应 `ranking_reward` 范围，不混入38／39系列全国周榜。

`app/business/gigantic_data/manifest.json` 登记源文件SHA256。current／next、47行国力表及114行reward15逐字节保存；`ranking_support.json` 为16条排行范围、4条item01及角色、10条item03及战术、魂容量定义的逐行原值子集，逐源文件哈希同时登记。目录内 `.gitattributes` 禁止换行转换，确保Windows／Linux离线校验一致。加载器校验哈希后返回副本，不修改原数据，不扩展共用客户端清单。

`ONISOUL_GIGANTIC_RANKING_VERSION=current|next`（默认current）只影响新建事件。事件创建保存 `rewardTables.version/sha256/rewards/tiers/gains`；旧事件没有快照时在首次冻结固定一次，后续配置切换不影响已冻结事件。关闭冻结前完整验证16档所有槽、道具类别、角色／战术引用与魂容量路由，包含当场无人能取得的档位。

**原表分歧**：贡献奖4张卡 `item01_0203901/0204001/0204501/0204601` 在OT和T均为 `enable=false`，而原排行奖励确实引用它们。`RewardDelivery` 精确按ID及角色parameterId允许可信奖励和收件箱兑现，返回的原定义仍保留false；商店等 `ItemDelivery` 路径仍拒绝，不伪造技能或改原表。其余停用道具没有扩大开放。

最大伤害奖的10种item03为战术堆叠；沿用既有投递层，没有证据就不另造战术容量。贡献奖的魂容量与武将实例容量分别验证整包满仓转投。

## 结算命令、冻结与幂等

显式服务入口：`raids.settle_due(event_id=None)`，实际委托 `GiganticSettlement.run()`。后台可在登录或查询**之前**显式调用；自然排期结束后由后台调用此命令，本PR不新增定时进程，也不在玩家GET里隐藏触发。返回 `{eventId: {playerId: complete|pending}}`；指定未知／未关闭场次拒绝。

`LocalGiganticSchedule.execute()` 在开／关／切／恢复排期控制事务提交后调用 `settle_due`。Portal已有结束按钮无需改动即可等待真实发奖完成；切场立即收口旧场，不给新场加旧积分。控制收据与关场已提交但发奖失败时，会显式报错；重放**同一**控制命令会读原控制收据，再重试结算，不再另建新场。所有这些是本服服务端规则，不冒称原服调度方式。

冻结使用和出击相同的共享事件锁，保存报名国家、成员分数、两类本国名次、全国国家名次、幸运记录、目标行和已有附加奖池。之后每次只锁一名角色及共享事件，避免超过存储256条记录上限。排名和奖励与角色之后移籍、更新姓名、再次开场隔离。

本服排名规则：有攻击且累计伤害为正、对应分数为正才入个人榜；未出击仅报名及0伤害者无个人排行大奖。同分用竞赛名次 `1,1,3`，并列者各得对应同档全奖，玩家ID仅稳定列表顺序；不平分、不随机择一。国家同分亦用竞赛名次，不给零贡献国家虚构名次。

永久收据键：`gigantic-settlement:<eventId>:<countryId>:<playerId>:<category>`，category 分别为 `contribution`、`maxDamage`、`target:<tierId>`、`pending:<originalKey>`。玩家账本的 `settlementReceipts` 与库存／`socialInbox`包裹、已领目标和事件的用户完成状态在同一事务提交。发奖失败则该玩家事务整体回滚，已发完的其他玩家不回滚；未知COMMIT结果可重读收据再执行。反复运行不更新已完成用户，不制造新包裹或实例。

九档目标先检查原 `claims`；已手领者不再发，未领而已达标者逐档自动入账，满仓整包走现有 `grant_or_parcel`。首档药品min2/max1沿用既有精确兼容修正；关闭后收口不受结果展示期或移籍影响。目标定义在结算冻结时固定。

历史 `extraRewards.status=pending` 逐原键单独补发；已存在奖池行冻结，缺行仍保留pending，日后恢复真实行后再次运行可兑现。缺源不伪造补偿、不清除权益。随机选择采用事件／国家／角色／奖类的固定种子，失败重试稳定；物品和数量写入收据。

## 真正只读的查询

结果／个人与国家排行／战况／目标进度／战果读取及 `getEventStatuses` 使用 `state.snapshot`：显式repeatable-read一致性只读事务，只有SET／START READ ONLY／SELECT，不插入空共享记录、不执行角色准备、不同步行动点、不发奖、不推进修订。

与第一步的变化：状态探测不再写兼容资格；资格只由已有报名命令在开放期、真实主城权限满足时提交。PC原生事件按钮依据活动缓存可见，`PoliticButton.goGiganticRaidBoss` 进入首次唤醒／报名链；未取消服务端权限检查。新增行为仍需原客户端批次验证。

## 国家加成与幸运列表

原47行依次为：1名30%、2名25%、3名20%、4–10名15%、11–30名10%、31–40名5%、41–47名3%。结果的 `gainRatio` 来自该场冻结表，移除100占位；没有名次返回0。

每个有名次国家持久保存 `nationalPowerGains[country]`：`eventId/countryId/rank/gainPercent/eligibleFrom/validFrom/validUntil/active/status/reason`。现有国力仍为gold-only，基数、有效期、叠加规则无可信证据，因此 `status=pendingIntegration`、`active=false`、`validFrom/validUntil=null`；权益保留，尚未乘到任何供纳、国力、贡献、奖品数值。`rankings_aggregation.gigantic_gain_context` 与 `local_national_power.gigantic_country_gain` 为同源只读国家接口，结果页返回同一记录；不能据此宣传全面国力重构或已生效。

幸运新记录保存 `phase/count/username/operationId`。`luckyCountList` 保留PC兼容的数值次数键；同次不同阶段把所有姓名按记录顺序拼接，包含阶段标签，避免字典覆盖；`luckyRecords` 保留逐条结构。旧记录缺phase时保留全部姓名，不猜历史阶段。

## reward15_01三行的诚实边界

| 原行 | 可确认的A组黑魂 | 非A原槽（原数值保留） |
| --- | --- | --- |
| `reward15_01_00001`（简单） | 100，权重1 | `country_00290_random`×1／ratio1；`item16_0001500`×1／ratio10；`country_00291_random`×1／ratio20 |
| `reward15_01_00002`（普通） | 300权重1、200权重4 | 同上三种引用／数量／ratio |
| `reward15_01_00003`（困难） | 1000，权重1 | 同上三种引用／数量／ratio |

按首领原 `reward[difficulty]` 选择，A组交给现有加权组解析器，放普通战斗 `result.payment/toInbox`，不重复到附加奖。该组选择算法沿用本服既有组策略；不称恢复了全部原服随机算法。普通权重使用原1:4，不篡改数量。

OT／T的 `reward99_country` 存在 `country_00290`／`00291` 的 **self国家映射**；查过OT文件清单、JSON引用和安装树，未找到两种 `_random` 的原随机池或概率算法。绝不把self映射当随机表。装备独立槽ratio10也未拿到原独立概率算法；三个非A槽逐字段保存到 `basicRewards[operation].unresolvedSlots`，状态pending、缺口原因分别为 `missingRandomRewardTable`／`independentProbabilityUnverified`，不擅自按10%／20%抽取，不伪发装备或国家随机卡。

基础已发组、原行、国家和未决槽跟随战斗操作同事务提交；操作重放不再次发黑魂。结算保留这些未决槽并返回用户pending，已达目标及两类大奖仍能兑现；该缺口必须后续补证，不能报告基础池完整恢复。

## 验证记录

独立 `tests/test_gigantic_settlement.py` 覆盖两国本国隔离、并列／0伤害／报名资格、16档逐槽和边界、两种满仓路线及真实收件箱领取／重放、九档目标和旧pending、手领奖防重、失败事务重试、4线程竞态与100次重试、版本／旧场快照／移籍、47国全部百分比、跨阶段幸运、关／切场重试隔离、基础三行、数据库SELECT-only读取。所有存储为内存适配器或SQL记录器，无运行目录／本地数据库写入；未做真实MySQL并发、客户端或Portal实机点击验收。

相关24个测试模块按改动分批验证，共344个唯一用例全部通过（新增独立结算26个），最终0失败／0错误／0跳过；旧原表专项2项在显式只读源配置下补跑通过，其余均可离线运行。契约检查402端点／392边／111批次、0问题；4份原表字节及45条依赖原行逐项比对无改动。公开配置暂存检查与PR最终提交信息见PR说明；新增代码均为**客户端待批次回归**。
