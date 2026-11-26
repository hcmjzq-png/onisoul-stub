# 物语菜单 openQuest 关闭模式探测修复

现象：进入物语菜单时，客户端自动探测 event2/event/event3，旧主线把这些请求委派给阻断占位处理器，HTTP 200 但带 `errorReason`，触发客户端联机中断。random/random2 存在相同委派缺口；本次统一修复五类关闭模式探测，按同一根因计一项。

修复：在 `StoryQuest` 后、local debug 前只包装 `quest/openQuest`。仅接受五类模式的菜单参数 `questType`／`token`，先核对会话中的玩家身份，再回显类型、`questIds={}`、`addWork=false`；不加载玩家、不创建任务／run／ledger、不发奖。story、空值、未知类型及带额外参数的请求原样委派前置处理器。其他 read 接口不重新注册。

字段来源：`succeeded/now` 沿用既有协议信封；`questType/questIds/addWork` 为 bundle 消费结构，见 `docs/api_schema.md` 与 `docs/analysis/quest-contract-20261115/README.md`。空映射为既有关闭态兼容策略；原服活动排期、随机开放规则仍待验证，不宣称恢复活动玩法。

环境边界：普通主线、local-test、cloud 均提供同一无副作用应答；未开放本地文件、挂载、调试写入口或其他模式。未登录探测仍认证失败，且不触库；原公共错误机制不变。

验证：基于真实 `build_registry` 的内存菜单序列为 getQuestProgress → getQuestCompleteFlags(story) → getQuestRewardOpenFlags(story/1) → getChapterData(story/1/1) → openQuest(event2/event/event3/random/random2)。检查 HTTP 200、无 `errorReason`、关闭态精确字段、全账号状态序列化字节不变，并覆盖未登录、不触库、未知／写形参数拒绝、story 十条路径、其余十九个巡检区域及 debug 前置投影。

记录分歧：旧台账“其他19章”实际指两章共二十个区域中排除 MVP 的十九个区域，本次更正称谓，支持范围不扩大。

本批仅源码及内存回归，未部署；客户端待批次回归。未操作运行目录、后台服务、运行数据库、游戏客户端或云端。后续验收从菜单继续到章节／区域及一次探索，按真实失败请求推进。
