# 普通恶鬼 R07／R11／R13（Item #48）

基线：`71c85677ea28673505dc05956ff370c3f1821d66`。服务端实现及定向回归已完成，**客户端待批次回归**；未部署、未连接数据库、未修改本地运行目录或客户端。按本任务文件隔离边界，只更新本专属验收记录。

## 来源与未恢复规则

- `bundle`：原 PC `HTMLRankingMediator_RaidBoss.cs` 的 `getDistributeMsgCore` 分别传 `raidBoss_personal_daily`／`raidBoss_personal`；原表每类 7 档，覆盖个人名次 1–100。
- `bundle`：`ranking_reward.json` 有 26 行 `raidBoss_national`，按 `RANKING_050001`／`050002` 分为两组；`ranking.json` 前者 disabled、后者 enabled，另有 enabled 的周国家榜。只选 `050002` 的 13 档，不叠发旧组；国家名次奖取 `raidBossNationalCountry` 的 3 档。
- `bundle`：`reward08_ranking_current.json` 对应 43 行奖品全部是 `group=none`、概率 100%、上下数量相同的固定槽，逐槽累加；原数值没有调整。
- `bundle`：147 行 `raidBoss.json` 的 `punishSoulFix`／`punishPointFix` 及 Owner/Friend Ratio 字段确实存在。**Fix 等同最终参与分配的语义、等级插值、最后一击包含参与份额、非伤害发现者资格，均为本服策略／原服待验证**，不把字段名当成原服完整算法。
- `待验证／本服策略`：日界为 UTC+8 00:00，周界为周一；个人日／周奖按国家内名次，积分相同并列且跳号。国家结算使用周区间，个人全国积分名次采用 enabled 的 `050002` 奖组，国家积分为各角色之和，国家奖仅发给该期有正积分的角色；国家归属沿用现有榜源的最近计分国家，在冻结后不再改变。这些周期与资格策略不是已恢复的原服规则。

只读数据包 `app/business/raid_data/` 包含 43 行排名规则、43 行奖励、3 行国家榜定义，以及所需的 34 种原道具与 character/draft/potion 依赖。`manifest.json` 记录完整源文件 SHA256、逐子集 SHA256、行数及原 PC 消费者 SHA256；逐行与原表核对一致，运行时校验子集 SHA256。包内无机器路径和连接信息。结算专用 catalog 固定使用这些原行，库存上限及实例分配继续调用既有服务，不改全局 catalog。

## R07：击破最终参与分配

入口仍是 `battle/executeBattle` 的 `RAIDBOSS_BATTLE`，没有新增客户端协议字段。

1. 遭遇保存稳定 `encounterId = owner + boss + 首次index`，后续攻击版本推进不更换该身份；旧遭遇首次写入时补身份。
2. 最后一击事务锁定发现者、当前攻击者及本遭遇所有 `attackCount>0 && totalDamage>0` 的真实参与者；锁集合变化时先回滚预检、重新按存储顺序取锁，不在持锁后倒序追加。无关遭遇不扩大此事务锁集合。
3. 发现者与有效伤害参与者按用户去重；非最后一击者按原 Fix 范围和角色倍率、沿用既有等级曲线发魂／点数，无额外伤害倍率、无额外家宝抽奖。最后一击者保留原 punish 奖，参与收据标记 `includedInAttack`，不重复加 Fix。已解除好友但之前有效造成伤害的角色保留所得资格。
4. `encounterId + userId + participantAward` 收据和所有库存、收件箱、HP、榜分同一事务提交；任意收件人失败整笔回滚。收据在遭遇内保存，确认删除后旧单调 entry 无法再次命中遭遇；原攻击收据仍能重放。缺失真实参与者时不吞奖，整笔失败等待恢复角色后重试。
5. 攻击奖和参与奖统一 `grant_or_parcel`；魂或实例满仓走整包收件箱，稳定来源身份防复投。未发过奖的旧/最小表若缺 Fix 字段，使用 0 占位，不臆造数值。

## R11：显式期末结算

独立入口 `RaidSettlement(raid).settle_period(kind, start)`，`kind` 为 `daily`／`weekly`／`national`，`start` 为 ISO 日期，周结算必须是周一且区间已结束。例如在既有服务进程／运维任务中调用：

```python
from app.business.raid_settlement import RaidSettlement

settlement = RaidSettlement(raid)  # 既有 RaidBattles 对象，使用其 catalog/atomic
settlement.settle_period("daily", "2026-11-26")
settlement.settle_period("weekly", "2026-11-16")
settlement.settle_period("national", "2026-11-16")
```

- `freeze` 先在榜源锁下持久冻结名次、国家、奖品数量；单独冻结不会给库存发奖。同一个 `kind:start` 再调用读取原快照，后续计分变化不改其名次和奖品。
- 每次发奖仅锁 1 名角色和该期结算记录，库存／整包转投／`paid[userId]` 同时提交；支持超过 256 名获奖者，不突破存储层单事务 256 记录限制。中途中断允许部分角色已到账，其余下次按同一期恢复；不声称全榜一次性原子到账。
- 所有收件人处理完标记 `complete`；并发调用、提交前回滚、提交已落库但回执丢失的重试均读取持久收据，不双发。
- 六个普通恶鬼排名查询只加载玩家和 `SELECT` 榜源；不建收据、不调用结算、不做周重置、不预留缺失的 shared key。
- 本 PR 提供独立入口，没有接 cron／定时器或改 `app/main.py`；**需要运维显式调用，GET 不会触发期末发奖**。未接本任务范围外的通用国家排行新路由。

## R13：收据归档

取消攻击收据／operation 达 10,000 条即拒绝继续讨伐的硬限制。完整收据超过 512 条时，压缩已结算且结束超过 7 日的旧记录，尽可能收缩至 128 条；活跃、7 日窗口、缺少结束依据的旧格式收据优先保留，因此 128／512 是历史压缩目标，不是活跃收据的拒绝阈值。

- v1 击破已在 HP 事务内全员结算，可安全归档；v1 已经过期 7 日的攻击也不再有未发最终奖。旧格式缺乏结算证明的一律保留，不追认旧参与奖已发。
- 玩家行移除完整旧 feed，shared archive 保存计数、SHA256 链摘要、各 owner 的退休 index 摘要；旧 entry 依靠原单调 index／`find` 机制拒绝，不可能再次扣费发奖。退休高水位不拿来拒绝更早生成、仍存活的其他遭遇。
- 被裁剪收据对应的 operationId 转成 SHA256 → 原 intent 的持久绑定；以后复用同 ID 换 entry 仍拒绝。该紧凑绑定随真实历史增长，不设造成停玩的数量上限；没有宣称所有历史总存储恒定。
- 压缩按收据排序一次、按 operation 扫描一次，避免逐收据反复遍历全部 operation。未领奖包裹及其 issuance/tombstone 不裁剪。
- 专项构造 10,020 条已结束大 feed 后继续真实攻击：收缩至不超过 128 条完整收据，玩家收据体积小于原来的 5%，归档加 10,000 级 operation 绑定小于 1.2 MB；新攻击与活跃重试仍成功，归档前 operation 换 entry 被拒绝。

## 验证

125 个不同测试用例全部通过，0 失败、0 错误；原先因环境变量跳过的原 PC C# 消费者及原表专项，已指定既有只读源码／表目录后单独执行通过，最终覆盖无跳过。

- `tests/test_raid_settlement.py`：24 项，覆盖全员参与、发现者去重、满魂／满武将包裹、并发击破／结算、回滚／丢回执、快照冻结、日周边界、国家奖组、260 人批次、GET 只读、自包含原表、10,000 级归档和活跃保护。
- `unittest discover -s tests -p test_raid*.py` 的其余 62 项；另有 `test_local_raid_debug`、`test_gigantic_raids`、`test_audit_batch2_combat_raids_vs` 共 39 项。旧测试仅把事务 fake 改为支持新声明 shared key，并把故障注入切到实际统一发奖层。
- 数据包 9 张表逐行对照原表，完整源 SHA256 与子集 SHA256 均相符；未写原表。
- 并发与事务故障使用同一存储契约的串行锁／回滚内存适配器；未连接真实 MySQL、未启动新实例。原 PC 测试编译原消费者片段验证历史／回包，不能替代本批发奖的客户端实播。

后续：owner 审批合并后，安排既有客户端批次回归并显式接入运维结算排程；Fix 分配含义、原服周期／国家资格继续保留待验证，不因服务端测试通过改写为原服已恢复。
