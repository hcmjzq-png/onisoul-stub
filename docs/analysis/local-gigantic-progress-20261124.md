# 大合战阶段与连锁本地闭环

S-11 已修本地阶段测试范围：正常客户端报名→共享账本→调试连锁／阶段推进→正常信息读回→逆序回退；没有实现大合战战斗、伤害或结算奖励。

## 字段证据与兼容边界

- `bundle`：原 `giganticRaidBossScene`、`giganticRaidBossInfo`、`giganticRaidBossStatus` 消费 monsterId、phase、chain、chainTimeLeft、hp、damage、endTime、attackList、needPoint、punishPoint、contributePoint、contributeRank、nextLuckyCount、newestLuckyPlayer、giganticRaidBossPoint.status。原正常报名／信息 API 及两个 debug API 名来自客户端包装。
- `bundle`：安装表 `giganticRaidBoss_00016_08` 的 minHp=3840000000、phase=50、firstCost=[40,0,0]；defines.gigantic_chain_expire_time=300。HP 用可准确表达的双精度整数返回，不能截断成32位。
- `待验证／本地兼容策略`：显式30分钟、单参与者测试场，固定该原表首领，采用其 minHp，阶段从1开始至该定义上限50；推进阶段+1并清空连锁，连锁+1并续期300秒。原首领抽选、阶段成长、难度和连锁战斗计算仍待验证。
- `待验证／占位`：无实际战斗时damage=0、attackList={}、punishPoint/contributePoint=0、contributeRank=-1、nextLuckyCount=0、newestLuckyPlayer=""、奖励status=lock。不会发放积分或奖励；非空大炮和非0难度明确拒绝。
- 本场不发布到原主城活动入口，F11兼容面板调用正常HTTP报名与信息API，使用现有WebApiClient和真实Token；调试推进由桌面工具发出。没有把前端显示值当作服务端存档。

## 2026-11-24 客户端实测

时间取本地客户端网关日志原值：

| 操作 | 客户端正常读回 |
| --- | --- |
| 14:37:54正常报名及信息 | phase1 / chain0 / HP3840000000 |
| 桌面推进连锁，14:38:51读回 | phase1 / chain1 / 剩282秒 |
| 桌面推进阶段，14:39:28读回 | phase2 / chain0 |
| 桌面撤回阶段，14:39:50读回 | phase1 / chain1 / 剩223秒 |
| 撤回连锁，14:40:05读回 | phase1 / chain0 |

MySQL同时读回相同账本；报名、连锁、阶段分别有可逆记录，带冲突保护。最后撤回报名、结束测试场，玩家基线除内部_revision外没有变化，金钱76137、武将19、建筑25均保留。新建服务实例读回证明状态来自数据库。

## 回退、资源与测试

调试操作要求稳定operationId；同次重试不重复推进，改请求或已撤回编号拒绝，退役编号跨新测试场保留。读回按实际时间投影连锁到期，不写入账本；并发更新导致共享状态不符时拒绝撤回。到期测试场仍可逆序回退，未撤回操作阻止结束。

F11兼容包SHA256：`08e918540d11ae1ead07a7d71142bff447b711f1bb96320a4ff29ad487c0bb01`。保留26744个其他方法和24个其他资源，保留F8/F9/F10及收藏请求编号。备份层回退顺序：gigantic-client→national-power-client→paid-pack-client→collection-client→F8。没有新增实际404 URL，资源累计仍61，不计入服务端根因。

新增10项测试：8项服务端（64位HP、报名、防重放、到期、最大阶段、门禁、冲突及回退），1项客户端二进制正常API验证，1项兼容层安装回退。27项既有关联测试通过（客户端及安装8项、通用状态16项、行政门禁3项）。
