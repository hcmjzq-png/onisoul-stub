# 本地军师租期与临近到期闭环

范围：既有本地 PC、正常军师 HTTP 租用／启用、正常主城读回、临近到期调试和分层回退。租用、启用由桌面工具调用正常接口；没有把缺失的原军师选择场景按钮记为通过。战斗费用减免效果不在本次验收范围。

## 协议来源与兼容范围

| 内容 | 来源 | 实现 |
| --- | --- | --- |
| `getUsableNavigators` 的 `activeNavigatorId/navigatorIds` | bundle，`NavigatorChangeEnv.Start` | 默认及租用军师原表 ID，索引字典 |
| `getNavigatorDetails` 的 `navigatorId/navigatorDetails/color1..9/status/expireAt` | bundle，`NavigatorChangeSelectRental` | `hirable/activatable/active` 由真实租约和选择计算，时间为 double |
| `hireNavigator` 的 `credit.amount`；`activateNavigator` 成功回调 | bundle，原 wrapper 与租用选择器 | 原子扣费／租期，返回绝对小判余额；启用需有效租约 |
| 莫莉卡 `navi8001101/color1`、238小判、2592000秒 | bundle，安装 navigator／defines 表 | 不改价格和租期 |
| 地图 `navigators.activeNavigator/expiredNavigators` | bundle，`Politic.resetMap/PoliticFSMNavigatorLeaseOver` | 到期自动切回原军师，成功地图读回一次通知；失败读回不吞通知 |
| 临近到期改为60秒 | 待验证：原服精确时长无证据 | 明确采用本地调试窗口，未租用或已到期时拒绝 |
| 回退收据、延迟旧会话写入拒绝、到期状态合并进调试回退 | 本地兼容语义 | 原子差分和冲突保护；不向 HTTP 暴露内部账本 |
| 到期脚本中的提示文案及继续城下町 | 本地兼容资源 | 使用原解释器、原布局；不打开缺失的原军师选择场景 |

静态简表的 `getUsableNavigators.type:int` 实际来自选择器本地回调，不属于该 HTTP 回包：`NavigatorChangeEnv.Start` 的 HTTP 回调只读两个命名字段；`selection_create` 的 `type` 来自 `NavigatorChangeSelectType.callback`。没有为这个局部字段修改传输编码。

默认军师的颜色从原表可用槽位枚举；原服其他解锁限制待验证。本地只开放认证过的 local-test，云端不安装这些处理。内部字段 `navigatorLeasesV1/navigatorRentalUndoneV1` 和共享 `local_navigator_v1` 不冒充原协议字段。

## 验收记录

- 桌面「军师租约」实际点击租用及启用。238小判→0，真实租约写入，30天到期 `1798089560`，状态 `hirable→activatable→active`；两次正常写入分别记账。
- 13:19:48 原 PC 正常地图读回 `navi8001101/color1`；13:22:26 到期后切回原 `navi8000601/color1` 并报告通知。首次因缺到期脚本锁住操作，资源单列。
- 已制作 `scr2_000015` 最小兼容包，目标 `scr/268747d7eda788d61616b9244151ff2f.unity3d`，SHA-256 `2ffe72116ca26997ff516de4b71e4f6328e92f1e683c31ba07919f1c0744f705`。内容是到期提示后选择答案1，返回主城操作；不伪装原美术或原续租菜单。
- 13:26:11 原 PC 地图再次读取到期并切回，13:26:12实际取得兼容包200，原画面显示到期提示；点击后按钮恢复彩色，能够继续城下町操作。
- 到期／切回／通知经调试收据完整撤回，恢复已支付的未来租约及当前选择。桌面实际点击「恢复租用前」，租约变为 `hirable`、费用返还238；撤回测试小判后恢复0。最终存档仅 `_revision` 和作废旧会话指纹不同，其他库存及选择恢复。最终原PC正常地图读回默认军师，无到期通知，主城可操作。

## 回退与限制

顺序：回退临近到期调试 → 恢复租用前 → 撤回测试小判。正常读回触发的到期、切回和通知消费均合并进活动调试收据，因此不会残留孤立到期字段。租约之外的存档修改保留；涉及字段冲突时整次拒绝。

租用请求无原生意图编号，活动有效租约吸收同会话重试；恢复租用前后，同一旧会话的延迟租用／启用拒绝。重载原客户端生成新会话可开始下一轮。自然到期且不属于活动调试收据时，旧租约回退可能冲突，此时保留现状并结束记录，不强制覆盖。

新增10项服务端测试、2项脚本／真实 PC 包测试通过，覆盖扣费与时间、无效颜色键、权限／余额拒绝、旧会话重放、到期读回、失败读回保留通知、跨到期时刻回包、两层撤回及冲突原子性。

本地运行文件和数据库快照只放忽略目录。服务端原文件备份于既有 runtime 的 `backups/navigator-20261124`；资源原本不存在，撤回时只移除哈希匹配的本兼容包。其他客户端扩展和资源不动。

资源统计核对：前三张资源 TSV 并集实际为60个URL（24+27+9），旧文字累计61多算1个。新增本到期脚本1个后，当前唯一URL累计61；这是计数纠正，不把资源算进服务端12类。
