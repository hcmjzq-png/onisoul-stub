# 业务代码索引

本目录包含已接入服务、共享组件和未接入候选。真实接线以
[app/main.py](../main.py) 与 [GameplayService.register](gameplay.py) 为准。
逐接口当前快照见 [endpoints.tsv](../../docs/project-status/endpoints.tsv)，
功能边界和真机状态见 [系统台账](../../docs/project-status/README.md)。

## 正常请求使用的服务

| 系统 | 模块 | 接入范围 |
| --- | --- | --- |
| 登录、角色、新手、建设 | `gameplay.py` | 目前的主要装配和处理器文件，后续按职责拆分 |
| 玩家库存、资料、普通商店 | `player_services.py` | 查询、保护、资料和限定商品交易 |
| 课题与升级 | `progression.py` | 已支持的确定性奖励、等级和任务门槛 |
| 主城建筑 | `city_services.py` | 移动、收纳、部署、限定升级、铺路和产品查询 |
| 建筑出售 | `city_production_services.py` | 只挂载库存建筑出售；背景/开工组件不是已接入生产 |
| 生产与批量操作 | `production_availability.py`、`tutorial_production.py`、`restaurant_production.py`、`fixed_resource_production.py`、`automatic_production.py`、`production_batch.py`、`production_task_actions.py` | 共享配方门槛、单次田地教学、计时/收获/经验、自动续产/有限耐久、一键/批量、取消/加速 |
| 生产结算 | `production_rewards.py`、`production_inventory.py`、`production_modifiers.py` | 原表物品映射和技能资格；抽选/道路/智力/协作采用明确兼容策略 |
| 建筑进化 | `building_evolution.py` | 库存最大等级建筑合并、原表品级和材料；新实例重置状态为兼容规则 |
| 卡牌出售与武将仓库 | `card_growth_services.py`、`player_services.py` | 武将／武具／战术出售、仓库读写及魂余额；战术出售和仓库操作身份边界见[验收记录](../../docs/analysis/general-storage-tactic-sell-20261130.md) |
| 普通武将强化 | `character_powerup.py` | 普通成功的费用、材料消耗、经验/等级/三围保存；随机成功和活动边界见[记录](../../docs/analysis/character-powerup.md) |
| 普通武具强化 | `equip_powerup.py` | 原PC费用／材料经验、装备消耗和成长同次保存；属性曲线为明确本服策略，[闭环与边界](../../docs/analysis/equip-powerup.md) |
| 普通武将进化 | `character_evolution.py` | 原表费用／概率、两种结果消费及已有技能觉醒；重置规则和资源兼容见[记录](../../docs/analysis/character-evolution.md) |
| 技能继承 | `character_inheritance.py`、`decks.character_wire` | 对应已学槽普通继承；统一补齐三槽协议；成功技能回1级，点数细则待验证，[记录](../../docs/analysis/character-inheritance.md) |
| 能力石、卸除及技能宝珠 | `character_items.py`、`card_growth_services.py` | 正常三条使用接口；技能成长、道具消费及返还同次保存；原PC数量／槽号与重试边界见[记录](../../docs/analysis/character-items.md) |
| 成就 | `account_progress_trophies.py`、`trophy_rewards.py` | 五类42档普通成就读取正常玩法计数；恶鬼35／普通合战10档及大合战9档统一发奖、转投、当前进度与绝对库存重放；另62档缺前置玩法，见[系统台账](../../docs/project-status/README.md#s03-新手任务与成长) |
| 恶鬼罗刹 | `raid_battles.py`、`quest_battle_formation.py`、`combat_rules.py`、`player_skill_effects.py` | 普通讨伐、救援、战报、35档目标领奖、日/周/国排名；原表字段与兼容规则见[验收记录](../../docs/analysis/raid-gameplay.md) |
| 身份兼容与插件日志 | `account_progress_services.py` | Cogid、插件读取/日志的白名单，不开放全部插件入口 |
| 好友与包裹 | `social_services.py`、`social_inbox_services.py`、`reward_delivery.py` | 7 个好友、2 个通用包裹入口；真实实例／物品、整包容量与防重；旅交易／收藏满仓转投 |
| 好友生产 | `friend_production.py` | 7 个原访城/配方/助收/加速入口；同一双玩家事务，日次数/分配采用兼容策略 |
| 普通主城旅交易 | `travel_trade.py` | 出发/状态/领取/中止4接口；原表费用/时长/奖励，本服抽样；旅次和操作收据、锁定、连续多趟；水运后置 |
| 资源市场 | `resource_auction.py` | 正常7入口、共享托管／双角色交割、操作防重、撤单和过期；原PC使用F5 COMPAT面板，卡牌拍卖未接，见[资源交易](../../docs/analysis/resource-auction-20261125.md) |
| 普通定时大合战 | `gigantic_raids.py`、`gigantic_schedule.py` | 正常报名、共享首领、真实编队出击和九档目标奖；大炮及额外奖仍缺，见[本批验收](../../docs/analysis/gigantic-gameplay-20261126.md) |
| 本服月签到 | `account_progress_daily.py`、`account_daily_policy.py` | 每月14格、每日一次及奖励收据；原服排期／奖励未恢复，见[签到记录](../../docs/analysis/daily-stamp-20261125.md) |
| 周期通知 | `periodic.py`、`show_off.py` | 好友申请/待领通知、公告与展示字段；演示广播默认关闭 |
| 未参战兼容状态 | `turf_war.py` | 只返回未参战哨兵，不是战争结算 |
| 权限拒绝 | `admin_debug_services.py` | 32 个管理/调试入口禁用政策 |

## 候选与暂未形成完整玩法的代码

| 系统 | 查找位置 | 接入前主要条件 |
| --- | --- | --- |
| 支城背景 | `city_background_services.py` | 支城真实解锁与所有权来源 |
| 物语和战斗 | `adventure_services.py`、`adventure_events.py`、`adventure_obstacle_services.py`、`adventure_battles.py` | 步进身份、权威战斗结果、通关与奖励 |
| 武将成长 | `card_growth_services.py`、`card_growth_transactions.py`、`card_growth_ninegrid.py` | 真实操作身份、资格、消耗与结算规则 |
| 经济和交易 | `economy_market_services.py`、`economy_services.py`；商城／旧旅交易候选另见 `economy_shop_services.py`、`economy_trade_services.py` | 卡牌拍卖、特殊商城及其他未接入交易仍需可信资格、托管和结算来源；已接资源市场见上表 |
| 战争 | `war_campaigns_services.py`、`war_campaigns_commands.py`、`war_campaigns_events.py`、`war_campaigns_views.py` | 活动、权威战况、事务适配和结算 |
| 排行 | `rankings_services.py`、`rankings_aggregation.py`、`rankings_periods.py` | 真实得分事件、周期、水位和快照 |
| 账号活动 | 账号服务中的未挂载项 | 原服活动、奖励和权益来源；本服月签到见上表 |

一个模块可以同时包含已接入和候选方法，不能仅凭模块名整体判定完成。
研究证据见 [九组汇总](../../docs/analysis/research-331/review/README.md)；历史补丁不能重新套到当前主分支。

## 共享组件

`registry.py` 负责路由，`contract.py` 读取原版契约，`response_shapes.py` 负责回包形态，
`placeholders.py` 负责剩余默认回包及明确拒绝。
`decks.py`、`mission_chain.py`、`mission_validation.py` 提供编队与任务规则组件。

后续接入优先沿现有会话、状态和事务边界实现，在系统台账中更新支持范围和验收。
候选组件的内部结构是本服实现设计，只有原客户端证据支持的字段才能称为原版协议。

`story_quest.py` 在主线注册领内巡检前两话20章菜单／付费run／结算；
`story_combat.py` 独立双方HP与回放；`story_rewards.py` 候选接四层奖励、国家展开与永久组件账本，`skill_growth.py` 按原技能表成长，不把技能经验放进库存。
`story_policy.py` 读取原索引／section／途中事件，以版本化本服权重执行；旧巡检handler已退出主注册，旧档和debug前沿不提供显示／发奖资格。物语成就不开放，第2.2步677项图标覆盖通过，其中537项按主人授权用同类真图标注COMPAT兜底；仍未部署或原PC验收，范围见
[第2.2步候选记录](../../docs/analysis/story-stage22-20261126.md)。
