# 本地付费卡包购买与阶次重置

只验收本地兼容单抽：正常 `politic/boosterPack/buy` 实际扣费、生成武将、累积阶次，`getRemains` 读回范围；调试重置与分层撤回。所有69个安装原活动均已过期，原 `boosterPack` 场景及资源不存在；使用现有PC内的F9兼容面板，不宣称原卡包场景、抽卡动画、礼包十连或票券支付通过。

## 来源和本地规则

| 字段／行为 | 来源 | 当前范围 |
| --- | --- | --- |
| 请求 `boosterPackId/quantity/cost/token` | bundle，原WebApiClient.buy | 只开放已准备的 `pack10001` 单抽，服务端核价，客户端报价无效时不购买 |
| 价格 `credit/creditSingleA..E` | bundle，booster_packs 原表 | 50／25／35／50／50／50 |
| `remains.busho`、`creditStepCount.singleRange/giftRange`、`receivedGiftExtra` | bundle，BoosterPackScene.Start、BoosterPackObject.setButton | 读回当前真实购买账本对应范围 |
| 购买 `items/characters/extraItems/toInbox/credit.amount/boosterPackId/remains/creditStepCount/receivedGiftExtra` | bundle，BoosterPack_Work.buyCallBack、createItemList | 原消费者需要的嵌套字典与绝对余额；容量不足整笔拒绝，无收件箱溢出 |
| 错价 `ErrorCode` 分支 | bundle，BoosterPack_Work.buyCallBack | 本地错误码值1为待验证；只刷新价格，无扣费／发卡 |
| 每抽一阶，A→B→C→D→E→default | 待验证：无原服阶次阈值证据 | 明确的本地调试规则，不冒充原服折扣档位 |
| 两个原表有效武将物品组成测试奖池、均匀选择 | 本地兼容策略 | 不声称已恢复原奖池概率；使用共用投递器真实生成可读实例 |
| `operationId` | 本地客户端扩展 | 每次点击GUID，同次重试不变；撤回后作废，迟到请求不能重新发奖 |
| 剩余次数-1、空附赠、活动测试开关 | 本地兼容策略 | 工具开启后才可买；不开放其他过期原活动 |

内部 `creditStepCountV1/paidBoosterOperationsV1` 和共享 `local_paid_booster_v1` 不属于原HTTP字段。正常原wrapper未扩展时购买会明确拒绝缺请求编号，不能用只有内容相同的两个请求猜测是否重试。

## 验收

- 首轮PC实际购买13:47:46，25小判→0、武将19→20、单抽阶次0→1；13:48:32同编号真实PC重试，仍仅一次扣费发卡。
- 初版兼容面板没有同步原页头缓存，现通过正常 `common/getPlayerParams` 读回再调用原 `UserStatus.updateResources/updateCharacterCount`，采用绝对值，重试不会累加。该兼容实现问题不算新增既有服务端根因。
- 修复过程中另发现并修复真实认证死锁S-13，独立提交及证据见[认证闭环](local-session-concurrency-20261124.md)。
- 最终版本13:52:54购买、13:53:17同编号重试，真实购买仍一笔、20张武将、小判0。页头立即显示0，原生编成显示20/400及新卡属性。13:54:09重置后正常读回rangeA、价格25；撤回重置后读回rangeB、价格35。
- 撤回正常购买及测试小判后恢复19张武将、0小判；最终存档只增加版本、作废请求号和武将实例高水位，库存与其他状态恢复。客户端刷新参数并重新打开编成读回19/400。

回退顺序：撤回调试重置 → 恢复本轮购买 → 撤回测试小判。奖品被编队、保护、转仓或修改时整次回退拒绝；作废请求和实例高水位保留，避免迟到写入或编号复用。

新增8项服务端、1项真实二进制和1项扩展安装回退测试；关联3项安装及1项收藏二进制回归通过。另16项状态调试回归通过。

## 兼容客户端构建与安装

用 `python -m tools.build_paid_pack_client` 指定当前客户端、源SHA、csc、UnityEngine、mscorlib和Cecil路径。源必须是现有收藏扩展包：`c9f054f81d75734da9db97d3afe0f42308cb8771a159ccca737c35bc8fee9107`；最终候选 `5c12af18555b0851957c2570713d8b3459620ca0b219f109b1654da067b9e837`。新增11个辅助方法、只加ClockTimer.OnGUI生命周期入口；其余26744方法语义与24个资源条目保留。

安装使用 `python -m tools.local_collection_client install --extension paid-pack-client --bundle <candidate>`；有独立 `backups/paid-pack-client` 回退记录，保留现有收藏和F8记录。撤回顺序是付费兼容扩展→收藏扩展→F8；哈希漂移拒绝覆盖。F9沿用F8已验证的local-test身份门禁，通过原WebApiClient与当前token发送正常游戏请求，不访问外部支付。服务端原文件备份为 `backups/paid-pack-server-20261124`。

最终版本补入跨程序集类型查找，原UIManager位于第三方程序集；修正此前仅查Assembly-CSharp导致的鼠标阻断失效。该问题由本兼容面板引入，已修，单独说明而不增加既有服务端根因数。
