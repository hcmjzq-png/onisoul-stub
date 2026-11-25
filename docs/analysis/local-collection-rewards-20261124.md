# 收藏领奖、读回与撤回

> 后续更新：2026-11-25通用收件箱已接整包满仓转投，本文保留本批当时的容量策略与验收记录。当前行为见[通用收件箱与满仓转投](inbox-delivery-20261125.md)。

2026-11-24，`politic/mypage/getJewelSeriesReward` 与 `getArtifactSeriesReward` 已在既有本地 Stub 接通。原 PC 宝玉御守与名物纪伊农渔具各连续领取两套，扣件、实际奖品、正常读回、同请求重放和撤回全部核对。仅使用同一客户端、MySQL、80 网关、18082 代理和 18081 Stub；未操作云端。以下时间为日志原值，未推断时区。

## 契约和兼容边界

**bundle**：原 `mypageCollectionSeriesParam.setup/reward` 对 `items` 的处理是“余数 + 可领套数对应的件数”。正常读取现返回余数及计算所得 `payableCount`；客户端重新构造实际持有数。宝玉每件消耗 `max(1, needAmount/items.Count)`，名物每件消耗 1。已核对安装的 261 个宝玉和 470 个名物系列，没有不能整除的宝玉布局。旧数量验收中可领数为 0，故当时的原始数量回包没有暴露这个差异。

**bundle**：领奖响应保留 `series.<seriesId>.payable/receive`、`reward.<itemId>`、`toInbox`。首次使用系列 `rewardFirst`，后续使用 `reward`；本轮奖励表不是新造数据，而是从已有原 `tableAssets.bin` 提取的 `reward04_mypage`，1462 行。

| 原资源证据 | SHA-256 |
| --- | --- |
| 既有原表容器 | `20b987a41c5ec8f0b70dfe65bf0383c7acf25cc755f38f5b4d9dbdaa361dc4f7` |
| `reward04_mypage` TextAsset | `e160220a2fe4b1ed81aa83c3a5424cea493e6acf83e2455a73f92e88288582cd` |

TextAsset 名称偏移 8614548、脚本偏移 8614572、脚本长度 1723627。原容器与表留在本机忽略目录；公开仓库只增加表清单和业务代码，不提交包或玩家存档。

**本服兼容策略／原服随机算法待验证**：每个奖励组按原表固定正权重抽取一项，数量在原区间均匀取值；不同组分别结算。实际纪伊农渔具重复奖励的 UI 同时写明“随机获得其中一项”，本轮六个候选均为权重 1、数量 1。不能据此声称恢复原服随机数实现。空奖励、坏引用和容量不足整笔拒绝；不扣藏品。溢出转收件箱尚未接入，`toInbox={}` 表示当前成功奖品已全部直接入库。

原请求只有系列 ID，无法同时区分“领取下一套”与“可靠 RPC 重试”。新增明确的**本地请求扩展** `operationId`：每次 UI 点击创建的 `execReward` 闭包生成一次 GUID，重试发送同一编号。服务端同事务保存编号、扣藏品、发奖与领取次数；相同编号只回放原结果。缺编号的旧客户端拒绝，编号复用到别的系列或已撤回也拒绝。响应字段没有新增。

新客户端仅改五个方法：闭包构造、两个发送委托和两个 API 包装，保留其余 26740 个方法体及其余 24 个包内条目。首次构建把请求临时 Hashtable 的 local 1 误取为尚未赋值的 local 0，F8 实测 `WebApiClient.getJewelSeriesReward` 空引用、没有发出 HTTP；已修正并增加实际二进制局部变量回归。此开发中修正不计作既有服务端发现。

## 原 PC 操作与 MySQL

| 阶段 | 结果 |
| --- | --- |
| 御守前置 | `debug/addCollections` 准备五件各 2；原 PC 首屏可领 2、已得 0，详情“所持数 ×10” |
| 12:16:29 首次领奖 | 原 PC 按钮发 `getJewelSeriesReward`，`payable=1/receive=1`，伊月 `item01_0162501` ×1 实际生成；武将 19→20 |
| 12:16:45 重试 | 验收驱动重放同一实际编号；完整玩家及收据均未变，仍为首次结果 |
| 12:16:57 再领 | 原 PC 新点击、新编号，使用重复奖励表，伊月 ×1；武将 20→21，`payable=0/receive=2`，原生弹窗及列表正确 |
| 正常库存读回 | 原 PC 编成正常读取武将 21/400，选中伊月可见名称与属性；原有五站位和三维未变。卡面读取中不阻止返回 |
| 御守撤回 | 桌面「更多调试 → 收藏领奖回退 → 撤回本轮领奖」实际撤回两次，恢复五件各 2、已领 0、武将 19；随后撤回藏品补发。原 PC 重新查询御守已得 0 |
| 名物前置 | 同一角色补发纪伊农渔具八件各 2；原生详情八个 ×2、可领 2 |
| 12:20:45 首次领奖 | 原 PC 详情按钮发 `getArtifactSeriesReward`，杂贺孙市皋月 `item01_0086601` ×1 入库，武将 19→20；关闭弹窗后八件均 ×1 |
| 12:21:01 重试 | 验收驱动重放首笔编号；完整玩家与收据均未变 |
| 12:21:15 再领 | 原 PC 再点击，从原六选一组得到色川盛直 `item01_0929301` ×1，实例与原定义一致；武将 20→21，`payable=0/receive=2`，八件均 ×0，领奖按钮禁用 |
| 名物撤回和读回 | 验收驱动调用同一撤回服务逆序回退两笔，再撤回补发前置。原 PC 切页重新查询纪伊，已得 0，八件均 ×0；MySQL 武将恢复 19 |

每次回退比较完整玩家：除 `_revision`、`collectionRewardOperationsV1` 作废请求墓碑与 `localCharacterDebugHighWater` 外恢复基线。没有用整档覆盖掩盖副作用；原资源、编队、任务、物语、建筑和两个生产任务不变。领取收据与藏品前置收据均结束。请求墓碑拒绝延迟重放，实例高水位避免复用已经撤回的奖品编号。

回退按逆序核对每笔实际差分；藏品或奖品已消费、修改、保护、编队、转移时拒绝整次撤回。保留其他未涉及字段，不删除审计记录。最后原 PC 再进入编成，正常读取并显示武将 19/400、种数 19，五站位和三维仍为原值。

## 构建、安装和回退

使用现有 Mono.Cecil、UnityEngine/mscorlib 依赖，从当前已有 F8 包构建到新文件，拒绝覆盖。CLI：

```powershell
python -m tools.build_collection_client --source <当前F8包> --source-sha256 <已核对SHA> --output <独立新包> --cecil <Mono.Cecil.dll> --pwsh <现有PowerShell7> --unity <UnityEngine.dll> --mscorlib <mscorlib.dll>
python -m tools.local_collection_client install --bundle <独立新包>
python -m tools.local_collection_client rollback
```

安装器核对既有本地身份、源包、候选和实际 HTTP 下发摘要，先持久化备份记录；下发验证失败恢复旧包，当前包有后续改动则拒绝覆盖。客户端扩展是叠加在 F8 上：先撤回收藏扩展，再撤回 F8。两者备份记录分开保存，未篡改原 F8 回退记录。

安装源 SHA 为 `68a8f6be96e161360c71a8516f22a99f02f77dcfbab8489401a69780c4a6f20f`，最终生效 SHA 为 `c9f054f81d75734da9db97d3afe0f42308cb8771a159ccca737c35bc8fee9107`。现有场景 HUD 修复及 F8 控件保留，原 PC 重载后生效；完整存档、收据和原包备份均留在本机。

## 测试与问题统计

新增 **12 项测试通过，无跳过**：领奖 8 项、安装撤回 3 项、实际客户端二进制 1 项。相关原收藏／状态 16 项也通过；未整轮重复已通过的其他接口。

```powershell
python -m unittest tests.test_collection_rewards tests.test_local_state_debug -v
python -m unittest tests.test_collection_client_install -v
$env:ONI_COLLECTION_CLIENT_BUNDLE = '<本机最终构建包>'
python -m unittest tests.test_collection_client_binary -v
```

服务端根因统计 **12 类／已修 5 类／未修 7 类**，逐类原因见[问题台账](local-debug-acceptance-issues.md)。本轮发放与领奖共见 44 个唯一资源 404，新增 8、历史合并 60，详见[独立资源 TSV](local-items-collections-assets-20261124.tsv)。灰图没有阻断本轮操作，未为它们暂停服务端工作或寻找原包；后续遇到阻塞直接制作本地兼容包。下一类从移籍冷却的正常写入、读取和调试清理继续。
