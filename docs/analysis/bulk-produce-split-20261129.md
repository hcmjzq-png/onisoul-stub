# Item 69 城下町批量生产与连续生产

全局「批量生产」恢复 `PoliticFSMCollectiveProduce` 原版筛选。只有空闲且耐久有效的 `IsSingleProduce` 建筑参与，使用各楼的 `SingleProduceCode`。连续生产仍由 `PoliticFSMProduct` 在手动配方首栋开工后接管。两者沿用 `politic/task/submitBulkProduceTasks`。

## 根因与修复

- 原城下町场景 `selectProduce` 有 `UIButton`、48×48 的 `BoxCollider`，其事件已绑定 `PoliticButton.onSelectProduce`。`PoliticButton.selectProduceStatus` 显示控件时按照 `ButtonType.produce` 设置交互状态。PR #187 的 `CropLabel` 又用同一个标记禁用了控件和碰撞体。原任务表的 `unlockProduce` 来自 `po_mission_00477`（索引 502）。本机相关回放中该任务尚未解锁，任务 5 已关闭。两次批量请求都对应 Unity 日志的 `start collective produce`，期间三个资源类别的单栋开工都有成功回包。`xN` 的 FSM 点击入口没有出现。
- `xN` 继续使用场景既有的点击绑定。显示阶段用可负担数量决定是否可点，候选来自原生同类空闲清单。点击后按建筑类型查询服务端实际可用配方，再按品阶解析配方 ID，并用 `PoliticBuilding.getProductCosts` 和当前内政点按原顺序挑选可支付前缀。教学配方 `product060_023_01_01_1_1` 只走首栋。服务端继续校验资格和原子扣费。
- 连续生产收到完整成功回包后才扣批量 HUD，并通过原 `updateProduce` 刷新每栋倒计时。拒绝、回包不全、超时都会释放等待图标。已发请求结果不明时读取权威地图和 HUD，迟到的成功回包会触发对账。`StatusView.resetStatus` 收到真实回调，避免旧补丁在刷新结尾调用空委托。
- 全局入口的四处 Item 65 IL 改写及田地查询辅助代码已移除。离线构建先从 Item 65 之前的 Tier 3 主包重建 Item 65 层，再用 `--wave1` 叠加当前连续生产与其他 Wave 1 改动。构建器会拒绝仍带旧全局田地补丁的 Item 65 底包。

| 批量成功回包字段 | 依据 |
| --- | --- |
| `producings.<buildingId>.productId` | bundle，原 PC 两条批量路径均按建筑实例读回配方 |
| `producings.<buildingId>.createdTime`、`dueTime` | bundle，原 PC `updateProduce` 读取，既有本地回包采用数值时间戳 |
| `succeeded` | 本机实测，现行 WebAPI 成功状态 |

离线候选的 SHA-256 为 `8179741e4476906f389f6c8a44b7713a71de60f46a2527fea55ab5e4e0ea068c`。与重建输入相比，24 个非程序集条目逐字节一致，25,465 个方法体结构校验通过，两层分别完成原 x86 WebPlayer Mono JIT。最终层 JIT 35 个方法。

## 原 PC 验收

1. 关闭旧城下町客户端，从「本地测试」重开。用任务 5 首收已完成、任务 `po_mission_00477` 尚未解锁、内政点和资源充足的本地测试角色。在城里放一栋空闲饭馆，田地、植林地、采掘地各至少两栋空闲建筑。
2. 点全局「批量生产」，确认饭馆启动计时，三组手动建筑仍空闲。代理日志的批量请求只应包含 `single` 建筑。
3. 依次在三类手动建筑中选普通配方，等首栋开始计时，再点 `xN`。检查本次批量请求只包含剩余同类空闲建筑及所选配方。确认每栋都出现倒计时，HUD 只减少这些栋的资源及每栋 1 内政点。
4. 用刚够一栋的剩余资源或内政点复验。`x1` 只开工一栋，`x0` 不提交。新号任务 5 先完成一栋的 10 秒教学收获，再验证普通配方。遇到拒绝或断线时，检查等待图标清除和重读地图后的实际计时、资源及内政点。
