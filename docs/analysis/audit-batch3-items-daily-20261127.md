# 全服体检 Batch 3-A：T07 / M10 / M11

基线：`origin/main 30a37f440cee4e7d9818cf24be30b754ae905c33`，2026-11-27。
本批仅改指定三份业务文件、新增一份测试和本报告；所有既有测试原样保留。
状态：服务端请求重放与内存事务回归；原 PC 客户端待合并后批次回归，未部署。

## 客户端与既有测试证据

只读核对指定分析目录的 `pc/` 反编译源码，未运行或修改客户端。

| 证据 | 核查结果及取舍 |
| --- | --- |
| `WebApiClient.cs:190-216` | `sendRequest` 最多 10 次复用同一 `form.data`，失败后等 3 秒；重发不会生成新请求身份。 |
| `WebApiClient.cs:1211-1232` | 能力石仅 token/potionId/characterId/count，宝珠多 slot；没有库存版本、成长前值或操作身份。无法安全区分同参连点和丢响应重试，不加入时间桶或同参去重。 |
| `DeckUseItem_confimation.cs:190-235` | 消费既有武将与道具响应；本批不改变成功响应的业务字段。 |
| `WebApiClient.cs:671-676` | 旧签到只发送 token，没有日期或 nonce。 |
| `UserStatus.cs:1799-1817`、`LoginBounusMenu.cs:158,285-293` | 从 stampCount/loginSheet 查中奖格，按 itemId/amount 增量处理；多次成功回调会再次应用奖励。无身份同日失败路径必须保持。 |
| `RewardProcessor.cs:25-70,244`、`UserStatus.cs:990-1009` | 四资源奖励进入 addResourceValue，HUD 按 maxAmount 截顶。保留原 loginSheet 完整奖额和响应结构，溢出不新增客户端未消费的 toInbox 字段。 |
| `tests/test_character_items.py:66-73,103-110` | 明确要求两次相同能力石请求各消耗一次；无效 operationId="fake" 继续拒绝。 |
| `tests/test_character_skill_items.py` | 保留一基槽位、任意正整数 use-all、成长链和合法连续使用语义。 |
| `tests/test_daily_missions.py:122-152` | 月签到满仓仍需成功，同日无 operationId 必须失败且存档不变。 |
| `tests/test_research331_h_login_stamp.py:112-125,192-202` | 明确测试重复签到不能重放增量成功、注入的 reject 溢出策略原子拒绝。保留这些旧路径。 |

`tests/` 全目录搜索 stampLoginSheet/LoginStampPlan/LoginStamp 后核对上述全部签到用例；
`tests/test_account_progress_services.py` 的 grant_or_parcel/收据/CAS 用例亦只读参考。

## 修复行为

### T07：显式身份防双扣

- 在 `CardGrowthServices.call` 的两个消耗入口接入收据；`CharacterItems` 的能力石与技能宝珠均经过该入口。
- 使用已有 `rpc_identity.operation_id` 格式：32 位小写十六进制，每次新点击生成新 ID，每次网络重试复用原 ID。
- 同一角色的 `itemUseOperationsV1` 是按提交顺序排列的列表，最多 512 条；能力石和宝珠共享窗口，跨接口复用 ID 拒绝。
- 意图摘要绑定接口与全部业务参数及其 JSON 类型，排除 token/operationId；重连换 token 可重放，改武将、道具、数量、槽位或夹带字段均拒绝。
- 保存完整成功响应（含 succeeded/now）。窗口内重放严格只读，不扣道具、不成长、不保存、不刷新 FIFO 顺序，并返回深拷贝。
- 消耗、成长、收据在同一草稿和同一次 `_save`/CAS 内提交；失败不留收据。
- 无 operationId 的原 PC 请求保持每次合法请求各消耗一次。没有安全状态锚点，T07 对未升级客户端的自动重发风险仍存在；这是本批明确边界。

### M10：月签到溢流入收件箱

- 保留 `LoginStampPlan.resource_overflow="reject"` 的已有拒绝语义和计划 fingerprint，避免已有签到存档因改计划而要求迁移。
- 月计划现有 `cap` 路径：直发 `min(奖励, max(0, maxAmount-amount))`，剩余精准转包裹；余额不超过 maxAmount。
- 复用 `SocialInboxServices.stage_parcel`。其调用的 RewardDelivery 校验、pending/resolved 结构与 socialInboxIssuances 发放凭证完全沿用既有契约。
- 发放身份由 campaign_id/fingerprint/day/ordinal 生成服务端摘要，来源为 gameplay/login-stamp，不接受客户端伪造发放字段。
- 盖章记录、直发资源、包裹、发放凭证及可选操作收据一起保存；发放或 CAS 失败全部不落地。
- 未新增响应字段；包裹由既有 `inbox/getParcels` 显示为玩法奖励，资源满仓时整包保留，腾出空间后可领，重复领取不再发奖。

### M11：显式签到重试成功重放

- `common/stampLoginSheet` 可选 operationId；`common/getLoginStampSheet` 仍只允许 token。
- `accountProgress.loginStampOperationsV1` 单独保留最近 512 条成功收据，FIFO 滚动，不因长期签到永久锁号。
- 意图额外绑定计划 ID、fingerprint 和服务端签到日；同日同 ID 重试返回原完整成功响应，其他 ID/无 ID 的同日二次签到仍失败。
- 旧 ID 跨签到日或计划冲突拒绝；token 不参与身份。重放不二次直发、不产生新包裹、不刷新日期或保存状态。

## 来源标注与兼容边界

- `bundle`（反编译静态证据）：既有 potion/character/addPoint、loginSheet/stampCount/nextStampDate、startDate/endDate 的消费者和类型沿用现有实现；不声称做过本次 PC 动态实测。
- `待验证`：本批未新增 wire 字段；operationId 是本服兼容扩展，FIFO/发放身份/分拆溢流均是服务端策略，不称原服规则。
- FIFO 窗口外已淘汰 ID 不再具有操作收据保护；调用端应使用唯一新 ID。签到仍受当天盖章记录约束，旧日期收据不能作为新日奖励身份。
- 原 PC 没有 operationId；本批禁止改客户端，因此 T07、M11 的显式幂等保护需兼容客户端在重试循环之前注入一次身份。无身份同日失败继续可能影响旧客户端体验，未宣称旧协议端到端问题全部消失。
- 保留 14 次/月、UTC+8、四资源各 100 的本服计划；没有新写死初始资源、武将或建筑值。
- 本批没有触碰 GUI、本地运行目录、MySQL、代理/实例或云端；未复制客户端、未建立新环境。
- 受五文件白名单约束，系统台账主文件未修改；本报告供主协调者合并时同步 S06 养成、S09 收件箱、S11.2 签到支持边界。

## 验证记录

- 新增 `tests/test_audit_batch3_items_daily.py`，18 项测试；全部使用仓库 fixture 或明确的内存边界数据，没有本机磁盘默认目录。
- 覆盖两个道具接口显式重放/参数与跨接口冲突/同参合法点击、各自实际超过 512 次操作 FIFO、并发、保存失败和丢响应、两个独立服务的 CAS 胜负与残余收据。
- 覆盖签到 0/35/100/120 仓位余量、四资源直发+溢流守恒、真实收件箱协议领取/重复领取、同日幂等/日期与计划冲突、跨月 514 次签到 FIFO、转投失败和 CAS 原子回滚。
- 初次定向执行 16 项，15 项通过、1 项新测试夹具错误：只挂 GameplayService 时 inbox 路由仍为占位；按 `app/main.py:56` 补挂原有 SocialInboxServices 后，该用例及新增两项定向测试共 3 项通过。这是测试装配修正，无需改变生产收件箱代码。
- `python -B -m unittest discover -s tests`：1627 项，214.668 秒，0 failures / 0 errors，`OK (skipped=71)`，exit 0；包含新增 18 项，既有 1609 项未改。跳过遵循既有可选依赖、客户端资源环境变量和 MySQL opt-in 条件，未启用数据库测试。
- `python -B tools/contract_check.py`：402 端点、392 调用边、5 场景、111 批次、1167 响应键（824 有类型），问题 0，exit 0。
- `python -B tools/check_public_config.py`：新增文件入暂存后 checked=1321，findings=0，exit 0。
- `python -B tools/check_public_config.py --staged`：checked=5，findings=0，exit 0。
- `git diff --check`：通过。未修改任何既有测试。

## 交付

分支：`hcmjzq-png/audit-batch3-a-items-daily`，目标 `main`；提交、未合并 PR 和 mergeable 状态记录于 PR 描述及协调者回报。
下一步是合并后为兼容 PC 请求注入 operationId，并在既有本地测试端对这三个接口做一次批次回归；本批没有扩大白名单执行此步骤。
