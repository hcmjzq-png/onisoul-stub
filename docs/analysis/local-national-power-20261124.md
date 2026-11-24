# 本地国力供纳、清零与排名加分开关

范围为现有本地实例、一个明确开启的30分钟金钱／无战争测试期。正常客户端供纳、调试加分、清零和开关共用数据库共享账本，支持逐次逆序撤回。原国政场景缺失，使用F10兼容面板继续流程，不声称恢复原场景、战争结算、历史排行、国家官位或国力商店。

## 来源与本地语义

| 字段／行为 | 来源 | 当前实现 |
| --- | --- | --- |
| `common/dedicate` 的 category／article，gold金钱物品ID | bundle，WebApiClient、DedicateOfMaterialsDialog | 正常API只接受1000金钱整数倍，真实扣费 |
| 1000金钱单位；上限石高×10 | bundle，MightOfNationDialog；每1000金钱1点为本地兼容规则，原服换算待验证 | 建筑逐个原float32公式求和，本角色1626，与客户端石高一致；本期上限16260 |
| `gainPoint/bonus/dedication.point/limit/rank/nationalPower/myRank` | bundle，MightOfNationDialog.onDedicate | 同一事务扣费和更新共享供纳；正常排名读回来自同一账本 |
| normal brief的dedicationRanking／battleRanking／nationalPowerRanking、nationalPower／dedication／kokudaka／change | bundle，MightOfNationDialog.updateInformation | 当前测试期真实统计，无战争；前期名次-1是未覆盖占位 |
| debug/dedicate 的score；resetDedication的nationalPower／score | bundle，原OnGUI回调 | 加分不扣金钱；清零当前测试参与者供纳、排名计分；不伪造金钱消费 |
| debugRankingNationalPowerAddScoreWithSwitch | bundle存在调用；原服准确范围待验证 | 本地开关只控制后续供纳是否累积排名分，国力和个人供纳仍增加；开关状态保存在共享账本 |
| ranking/getBriefOfNationalPower.brief.rank/score/lastRank | bundle，既有LedgerRankingsServices形状 | 当前真实排名分；无历史覆盖，不接受last查询，lastRank=-1占位 |
| 官位rank空字符串、未覆盖前期-1 | 待验证 | 不伪造原官位和历史名次，兼容面板不展示这些占位 |
| 测试期、初始零记录、单参与者范围、排名并列规则、operationId和回退 | 本地兼容语义 | 工具显式开启；没有把缺失账本当成空历史；每次点击稳定编号，重试不再扣费、加分或切换 |

共享 `local_national_power_v1/active` 保存测试期与计分；逐次收据持有玩家差分和共享账本前后状态。内部 `nationalPowerOperationsV1` 留下已撤回编号，迟到请求不能重放。任何玩家金钱或共享状态冲突，整次撤回拒绝；先撤回所有操作，再结束期次。活动期内阻止本角色移籍，避免账本国家归属漂移。

`MightOfNationDialog` 的原debug +5000按钮回调把可见国力增量写成1000；F10重新查询绝对值，绕开该原客户端分歧，不把静态读码发现当成新增服务端问题。

## 客户端与运行安装

F10面板的正常供纳走原WebApiClient、当前会话及正常API；供纳后读取common/getBriefOfNationalPower、ranking/getBriefOfNationalPower、common/getPlayerParams，再刷新原页头金钱。F9付费操作保留。桌面「国力供纳」负责准备期次和三项调试，原PC负责实际正常供纳和读回。

客户端在已安装付费兼容包 `5c12af18555b0851957c2570713d8b3459620ca0b219f109b1654da067b9e837` 上替换兼容辅助类；最终 `4c467484de05e11d047ece3f37eff423379e35c252190901da6346df73c55064`。新增两个辅助方法，保留其他26744方法语义和24资源条目，ClockTimer只有一处兼容Install调用。

构建使用 `tools.build_paid_pack_client --replace`；安装使用 `tools.local_collection_client --extension national-power-client`，独立回退记录。撤回顺序：国力兼容→付费兼容→收藏→F8。服务端运行备份为 `backups/national-power-20261124`；runtime管理员门禁布局与源码有既有差异，只插入对应本地例外，没有覆盖其他门禁或业务文件。

## 验收记录

- 原PC正常供纳1000金钱：76137→75137，供纳／国力／排名分0→1；同编号重试保持一次扣费。14:15:33／14:15:53原PC正常接口链记录。
- 桌面「供纳加7」14:17:37实际debug/dedicate成功，国力和供纳1→8、排名分1→8，金钱不变；14:18:02原PC正常读回8／8。
- 桌面「切换排名加分」14:18:27成功，随后原PC正常再供纳1000，金钱75137→74137、供纳和国力8→9，排名分保持8，14:18:55正常读回一致。
- 桌面「清零供纳」14:19:38成功；14:20:08原PC供纳／国力／排名均0。桌面「撤回最后一步」恢复9／9／8及开关关闭状态，14:21:36原PC正常读回。
- 继续逆序撤回第二次供纳→开关→加7→第一次供纳。金钱分别75137、75137、75137、76137，开关恢复开，排名8→8→1→0；14:23:16原PC最终读回国力0／排名0、页头金钱76137。关闭面板并结束测试期，最终存档只增加_revision和nationalPowerOperationsV1作废记录。
- 新增11项服务端、1项真实二进制、1项扩展回退、1项移籍保护，共14项新测试通过；另6项F9／收藏扩展、7项已有移籍、16项状态调试、3项权限回归通过。共46项不同测试，不把重复构建检查累加。
- 本轮没有新增唯一资源404；原缺失国政scene仍缺，F10是明确兼容入口。资源累计61，服务端本类别三个入口闭环修复独立计数。
