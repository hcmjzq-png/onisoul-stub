# 武将强化石、卸除与技能宝珠

2026-11-25：三个正常道具接口已接入，原 PC 实际使用、原生结果、入库及读回通过。不是仅调试按钮改库；准备测试道具后，客户端走原始请求与正常会话。

## 来源及支持范围

| API／字段 | 来源与规则 |
| --- | --- |
| `politic/support_item/useDopingItem` | bundle：`DeckUseItem_confimation.callUseUpItem`，请求 potionId、characterId、count；原 `ConflateItem` 提供 1／5／10 次；原20种攻防智／全能力石 |
| `useDopingItem.potion.<id>.amount` | bundle：扣除后绝对持有数 double，客户端据此计算本次实际使用数 |
| `useDopingItem.character` | bundle：完整新主卡；总三围已含对应 `*Add`，不再重复相加 |
| `politic/support_item/useDopingRemoveItem` | bundle：`callReleaseItem`，请求 potionId、characterId；原拆除铃 potion0000201 |
| `useDopingRemoveItem.addItems` | bundle：返还药品 ID→增量 double；按原预览由大到小拆分 100／40／30／20／10，不返全能力石 |
| `useDopingRemoveItem.changeItems` | bundle：拆除铃和返还药品的绝对 amount 映射 |
| `useDopingRemoveItem.character` | bundle：扣除吃石增量后的完整主卡，Add 归零 |
| `politic/support_item/useSkillPotion` | bundle：`callUseUpSkillItem`，请求 potionId、characterId、count，**slot 为字符串 1～3**；与继承零基槽号不同 |
| `useSkillPotion.potion`、`character`、`addPoint` | bundle：剩余药品数、完整主卡、本次获得技能经验 double |

**bundle**：技能宝珠原表 potion0000701 每颗 75 经验；`ConflateItem` 提供 1／10／50／100／500 和全数使用，全数按钮发送实际库存数，故服务端接受正整数，校验库存后结算。不能沿用能力石的 1／5／10 限制。`SkillLevelTableAccessor.getNeedExp(nowLevel,type)` 读取下一等级 `nowLevel+1` 原行的成长类型列；`skill.changeId/changeLevel/levelUpType` 控制原技能演进链。

**本服兼容策略／待验证**。能力石尾颗按原表上限截断，封顶后的颗数保留在库存。拆除清除增量，按原预览返还可表示为整颗的部分。详见[强化石封顶与实机验收](character-evolution-evidence.md#强化石封顶与实机验收)。技能跨阶切换原 changeId 后等级归 1、保留超出经验，终阶封顶舍弃多余经验。原服结算细节待证。缺表或环形技能链拒绝且不扣道具。保护／编队中的主卡可使用道具，旧 trusted-context 研究入口仍校验卡引用。

每次正常调用沿现有玩家锁和单次CAS保存角色与道具。2026-11-27合并PR #144后，useDopingItem／useSkillPotion可携32位小写hex operationId，两入口共享512条FIFO，完整成功响应与消耗／成长同次保存；同ID改API或参数拒绝，窗口内重放只读、不再消耗、不刷新年龄。请求字段与内部itemUseOperationsV1为**待验证／本服扩展**，既有响应字段不变，拆除铃不在新增收据范围。原PC无操作编号，仍不能区分合法同参新操作和网络重发，保留逐次消耗；兼容客户端需在重试前注入身份，窗口外旧ID也无保证。新增行为客户端待批次回归，未部署，见[道具与签到专项](audit-batch3-items-daily-20261127.md)。

## 原 PC 验收

| 操作 | 原生界面 | SQL／正常接口 |
| --- | --- | --- |
| 攻石小，使用 5 个 | 攻击 4390→4440(+50)，槽 50/2610 | atkAdd=50，道具 6→1；金钱仍 9,925 |
| 强化石拆除铃，使用 1 个 | 预览返攻石小×1／特×1；确认后攻击4390(+0) | 铃1→0，Add归零；小石1→2、特石0→1 |
| 技能宝珠，全数5颗 | 显示获得375经验，盾壱 Lv.1→Lv.4 | 余经验25、宝珠5→0；主卡三围及金钱不变 |
| 已耗尽宝珠／拆除铃、已消耗继承材料请求 | 正常HTTP拒绝 | 角色、库存、费用和计数不再改变 |

## 整批读回和回退

进化→强化→继承→吃石→卸除→技能宝珠连续使用同一张可撤回测试主卡。已有 20 张武将未作材料；准备的五张卡最终只剩一张测试主卡。花费 50,000＋10,000＋342＋3,000，金钱 73,267→9,925。正常 `common/getCharacters` 与 MySQL 完整投影一致，主卡 G2／60 级、三围4390、盾壱4级／经验25。退出并重开既有客户端，主城金钱9,925，进入原生武将页显示G2／等级最大、三围4390及盾壱4级；该次正常 `common/getCharacters` 再次返回60级／技能经验25。

回退限定本批卡、金钱、继承点、库存计数及四种道具键，先核对相关字段未变再应用反向差分；保留退休编号上界，避免晚到旧请求误用新卡。不会整体覆盖角色或无关进度。本地检查点与请求日志留在 runtime 私有备份中，不提交账号或 token。

整批逆向差分已执行，MySQL及正常接口确认恢复原有20张卡、73,267金钱，五张测试卡均不存在；道具、编队、继承点和库存计数逐项与检查点一致。完整玩家差分只剩版本号及保留的编号上界51。刷新同一个本地客户端后，原PC已返回主城并显示金钱73,267。

新增能力石／卸除 6 项、技能宝珠 7 项测试，覆盖三 API 普通注册、保护／编队主卡、拆除换石、非法／不足／超限／余数、连续相同合法使用、最后批次并发、保存冲突、正常读回；宝珠另测下一等级列、多级、跨阶、终阶、缺表、环链、槽号和大批／全数数量。

## 问题分类

- **正常服务端协议问题**：技能稀疏槽 CG-02，已修，见[继承记录](character-inheritance.md#cg-02技能槽稀疏回包的协议问题已修)。
- **功能补齐**：进化、继承、使用能力石、卸除、技能宝珠共五条 API，不把五条计成五个历史 bug。开发过程中纠正的继承技能等级和宝珠数量限制单独记实现纠正，不增加历史根因数。
- **资源**：两个进化品阶包已做同卡兼容，未称原美术恢复。原 PC 道具页还请求 item/0d4ec287343c54bb195aee7bbd410aae 和 item/4b31c6e0ef04f97fc2e66743ffe9fc14 返回404，图标空白但名称／数量／操作正常；两个URL未见于既有analysis资源TSV，新增观察2个，重试10／5次不计15个。旧 chara/1f96e90d2b893fd9b003c387f55fac5e 重复出现，不重复计新增。未重算跨玩法累计总数。
- **仍未恢复的规则／功能**：原服固有技／觉醒概率、大／超成功、辅助道具及活动、转生、武具进化、仓库转移；原服重置／溢出经验和继承点细节保留。普通武具强化见[已接闭环](equip-powerup.md)，G2/G4/G6本服补槽见[进化更新](character-evolution.md)；不能称整套养成或原服全部公式完成。
