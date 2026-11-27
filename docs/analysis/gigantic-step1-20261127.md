# 巨恶第一步：资格唤醒与本地热控

状态：代码已接入本工作分支，未合并、未安装、未部署；**客户端待批次回归**。
没有修改或重启既有本地服务端、代理、数据库或云端，没有启动第二份客户端／游戏实例。

## 资格来源与原表分歧

- bundle／安装表证据：`po_mission_00478` 的 index=503、bootCheckFunc=disable、clearUnlocks 含 `unlockGiganticRaidBoss`。
- 原表主城权限：任务2接受后给建设、任务10完成给编队、任务12接受给物语、任务13完成给收获。服务端继续从真实 missions 派生这些位，拒绝客户端伪造 `unlockBits`。
- **本服兼容策略（原服触发条件待验证）**：角色已创建，已持有上述建设／收获／编队／物语四项任务权限，且当前活动开放并距结束超过10秒时，`getEventStatuses` 首次唤醒，或正常报名同事务唤醒。
- 唤醒把 `playerId + eventId + policy + awakenedAt + derivedBits + missionStates` 写入角色的 `giganticRaidsV1.eligibility[eventId]`，没有完成503、发任务奖励或修改原表。重复唤醒复用原收据。
- `_unlock_bits` 仅在原任务权限仍满足且存在本服资格收据时投影巨恶位；资格收据保留首次活动来源。报名／新出击仍由统一窗口、本人报名国家、场次身份与当前权限检查；困难模式20级保持原状。未达资格者得到 recoverable 业务拒绝。

## 热控与历史

统一入口是 `GiganticRaids.current_window(store, now)`；探测、报名、context、普通攻击、目标、排行和期末读取全部走它。
`localControl` 与全部正常巨恶场次都在原 `gigantic_raids_v1/events` 共享记录中，与出击使用同一事务锁；控制需要 local-test 和精确 instanceId。
覆盖开启后，即使显示期结束也保持热控模式，直到 clear；无有效覆盖时使用原排期。

| 命令 | 行为 |
| --- | --- |
| start | 默认1800秒，合法原表boss；新 `local-<uuid>` 身份，冻结首领定义、chainTTL、规则说明，保存原首领整表SHA256版本；已有开放／结算场必须使用switch |
| end | 截止旧场end/close，立即进入结果期，resultClose=操作时刻+原配置保留秒数；封存原时段、管理员、操作ID、原因；再次结束不延长已有封存时段 |
| switch | 封存旧场，再以新身份开指定首领；同一秒切场以递增sequence排序，旧场term=last仍准确 |
| clear | 封存被覆盖场，恢复自动排期；若当天默认场已经被封存，保持该场结果期，下一默认场正常自动开始，不复活旧场战斗 |

控制请求要求 `operationId + expectedEventId`。管理员、完整参数和instance绑定收据；同ID同意图返回原响应，不重复开场，同ID换意图拒绝；陈旧页面／竞争管理员只可有一个成功。
控制收据、场次和未领奖励记录本轮不淘汰；这是小规模本地工具的明确保留策略，不声称解决长期归档。
首领原定义快照驱动实际战斗，即使原表后来变化也不改旧场；本轮表版本指首领表，不声称已经冻结全部期末奖池。
第25行 `phase=-1` 明确拒绝，不能当无尽模式；炮击与F11模拟没有改动。

旧场的成员、伤害、积分、未领目标及pending额外奖不删除；显式携带旧eventId可读旧战况／进度／结果及正常领取已达成的目标，超过显示期限仍保留权益；结束后移籍也按原报名国家解释旧目标奖励，新出击国家校验保持不变。
新出击只认当前场，新ID重试旧场攻击拒绝，已提交战斗的同操作重放仍只读原收据。
历史pending自动补发、基础reward15_01、完整期末奖与国家gain仍属后续结算步骤；旧客户端尚无历史目标选场页，不能把服务端权益保留宣称为原PC历史领取界面已验。

## Portal 安全及使用

安装合并代码后的本地预览可显式启动：

```powershell
python -m portal.server --preview --local-gigantic --host 127.0.0.1
# 或已有预览脚本（仅启动Portal，巨恶开关本身不启动/重启游戏服务）
powershell -File tools/start_portal_preview.ps1 -LocalGigantic -NoBrowser
```

访问 `/admin/gigantic` 并登录管理员，提供开30分钟、大玄武教经／大菩仁、切换、结束、恢复自动排期及来源／状态／剩余时间。
复用包裹面板的私有profile加载、精确本地数据库目标和健康instance门禁；每次读取／写入重新核对，健康HTTP在事务之外完成。
非local-test、非预览模式强开选项会拒绝启动；正式Portal默认根本没有巨恶管理路由。管理员路由要求直接回环连接及Host、禁止所有Forwarded头，写入另需同源Origin和会话CSRF。
网络结果不明时UI保留同一操作供重试，读回不会发奖。

## 失败信封、契约与验证

`OnReply` 检查 `errorReason`、`succeeded=false`、`recoverable=true` 及warning，优先显示message，拒绝后清理旧出击信息并停止成功分支。
金样位于 `tests/fixtures/local-gigantic-schedule-contract.json`，含脱敏请求、成功、可恢复拒绝、重复报名；不是原服抓包。
`tests/fixtures/client_gigantic_envelope_harness.cs` 只给GUI空签名，编译执行真实OnReply的6种信封，没有复制客户端或启动游戏。

本轮验证范围为内存事务请求重放／并发与权限单测、Portal路由门禁、C#真实回调、Vue类型检查及构建、API契约与公开配置检查；具体数量见PR。
全量 `python -m unittest discover -s tests -q`：1987项、0失败、104跳过，未触发已知#25旧断言失败；增补边界按改动分别通过13项场次专项及4项历史领取／国家校验用例。
`test_gigantic_*.py`：33项、0失败、2个已构建客户端依赖项跳过；`test_portal*.py`：23项、0失败；Vue类型检查与build通过，契约402端点／0问题，公开配置检查0发现。
真实原PC完整闭环和Portal视觉操作尚未执行；遵守本任务禁止修改／重启运行目录的边界，留待合并安装后在既有本地端做一次代表批次回归。
