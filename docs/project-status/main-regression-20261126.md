# 主线红灯修复与台账刷新（2026-11-26）

基线为最新 `origin/main` 的 `8d27da1`（含 PR #119、#120、#121）。所有修改和回归均在本次开发工作树执行，只使用指定的现有虚拟环境解释器；未修改本地运行目录、客户端或云端服务。客户端待批次回归。

## 复现与根因

先运行 `python -m unittest discover -s tests`：1341 项，1279 通过、57 跳过、4 failures、1 error，耗时 45.800 秒。五项红灯均保留对应回归检查，没有删除测试或关闭业务入口。

| 红灯 | 根因与修复 | 保留／新增的验证 |
| --- | --- | --- |
| 签到契约缺 `loginSheet`／`nextStampDate`／`stampCount` | 无会话派发走鉴权失败，原测试却要求成功字段；失败回包继续不携带奖励结果，测试区分成功／失败。另按原客户端修正两条契约的 `stampCount:int` 为 `double`，服务端原有成功字段齐全，无需补虚假奖励 | 认证后的浏览和首次签到逐字段验证类型；无会话失败不含三个成功字段；原重复领取、跨日、CAS、并发及回滚检查保留 |
| 收件箱旧档 `KeyError: actionPoints` | 事务内直接调用 `resolve` 不经过角色默认值合并，快照却直接索引缺失字段；改为复制已存行动点，缺失／空值投影为空 map，不补发点数、不改写原档字段 | 新增缺失、空 map、部分已存行动点的实际 SQL 适配器领取／读回／重试验证；原提交失败回滚及并发只发一次继续通过 |
| 大合战接口 HTTP 500 | PR #120 已将报名／战果改为真实事务处理器，历史占位测试仍注入虚构玩家并访问真实数据库，异常由注册器转为500；生产代码已有缺参和未报名校验，无需吞掉数据库异常 | 正常注册器无会话返回200和鉴权错误且不访问数据库；另用现有事务夹具验证缺操作身份、未报名信息／战果／出击均业务失败、玩家与共享记录不变 |
| 并行集成仍把资源市场当占位 | `auctionResourceBrowse`／`auctionResourceSearch` 已在 PR #119 接通；移入已挂载集合，取消与无关玩法耦合的全局270占位数断言 | 保留当前待接入口的边界、资源市场已挂载、鉴权、共享事务、并发和回滚检查 |
| 社交 SQL／HTTP 集成固定288占位数 | 当前非专用已降为252；改查本测试涉及的好友、通知和收件箱入口确实挂载，不再硬编码全局进度 | 真实 HTTP 生命周期、未建号轮询、持久化读回及双角色事务检查保留 |

## 协议分歧与来源

`docs/analysis/key_types.tsv` 的 `LoginBounusMenu.setup@0x1F3343` 记录 `stampCount` 为 `System.Double`。本轮另读原反编译 `LoginBounusMenu.setup` 和 `UserStatus.addLoginBounus`，两处均为 `(int)(double)hash["stampCount"]`：整数是消费后的转换，wire 数字先按 double 消费。因此仅纠正 `api_contract.tsv` 的两条签到类型，保留历史研究快照；字段来源为 **bundle**，不是新猜测的初始数值。

收件箱 `inventoryStatus` 为本服兼容扩展；原 `UserStatus.updateActionPoint` 遍历 map 逐项更新，空表不改变客户端点数。此处只兼容缺省快照，不迁移或重建缺失余额；原版初始化规则没有新增结论。见[字段台账](../api_schema.md)。

## 路由与文档

使用 `python tools/export_system_status.py --output docs/project-status` 刷新 [routes.json](routes.json) 与 [endpoints.tsv](endpoints.tsv)：402 条注册、150 条专用、212 条契约默认、8 条明确失败、32 条策略禁用，非专用合计252条。快照记录来源提交和 dirty 标记；导出不派发请求、不连接数据库，也不表示玩法验收完成。

- [系统台账](README.md)：刷新基线／统计并将重复编号8改为9，保留原12系统／58子项及原PC证据范围。
- [业务索引](../../app/business/README.md)：资源市场移入正常请求服务；同步已接大合战、月签到和剩余62档成就依赖。
- [根导航](../../README.md)：57改为58子项，补上 `portal/` 目录。
- [开发入口](../development.md)：移除已删除响应模板的文件引用，保留当前处理器／契约默认回包说明。
- [导出工具](../../tools/export_system_status.py)：纠正空活动和战斗／目标奖说明，避免下次导出重新写回大合战接入前的旧文案。

## 全量门禁

以下 `python` 均指任务指定的现有虚拟环境解释器。最终测试增加 `-v` 以记录每项跳过原因，没有启用任何 MySQL 或客户端产物验收开关。

| 命令／检查 | 实测结果 |
| --- | --- |
| `python tools/check_public_config.py` | `findings=0`；不扫描Git历史 |
| `python tools/contract_check.py` | 402端点、392边、5场景、111批次、1167响应键／824带类型，问题0 |
| `python -m py_compile <全部改动的Python文件>` | 8文件通过 |
| `python -m unittest discover -s tests -v` | `Ran 1345 tests in 42.293s`，`OK (skipped=58)`；1287通过，0 failures、0 errors |
| 差异检查 | 检查完整暂存差异、空白错误及私有路径／敏感信息；不提交本机日志或临时测试产物 |

最终跳过58项，均为既有显式条件；其中社交MySQL类继承新增旧档用例，因此比基线多1项跳过，不算通过：

| 数量 | 跳过原因 |
| --- | --- |
| 15 | `isolated MySQL opt-in required; not an in-memory acceptance` |
| 13 | `isolated MySQL opt-in required` |
| 8 | `explicit disposable loopback MySQL opt-in required` |
| 7 | `requires installed original combat tables` |
| 2 | `requires local converted PC scenes` |
| 2 | `requires built compatibility client` |
| 各1（共11） | Cog兼容客户端、本地PC bundle、F8 bundle、输入bundle、原始prefab、国力兼容客户端、PC启动脚本、付费卡包客户端、转换后的HUD、VS客户端bundle、转换后的VS场景 |

回归输出仍有既有 `ResourceWarning` 和 Starlette 的依赖弃用提醒，未产生失败。原PC与真实MySQL专项没有在本轮执行，不将离线测试通过记作部署或原客户端验收；PR待跨模型审查与owner批准合并。
