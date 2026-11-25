# 武将技能继承闭环

2026-11-25：接入 `deck/inheritCharacterSkill` 普通无辅助道具继承，原 PC 完成选槽、确认、成功演出、材料消耗及技能替换。MySQL、正常接口和重登读回一致；整批回退见[道具记录](character-items.md#整批读回和回退)。

## 规则与字段来源

**bundle**：`WebApiClient.skillAccessionCharacters` 的 `destCharacterId/srcCharacterId` 是实例编号；`destSkillSlot/srcSkillSlot` 是零基槽位，双方须为对应已学槽位；`potionId="empty"` 为普通操作。`DeckConflate_Skill.getAccessionOdds` 先检查 `inheritFlag/inheritClass/inheritGrade/inheritConditions`，再使用 `inheritRatio` 和十点保证；费用取原 `skill.inheritCost`。支持原条件语法 sex/dominus/code 的 valid/invalid 限定和匹配加减成功率，未知语法扣费前拒绝。

**bundle／原 PC 文案**：“若继承成功，技能等级会变成1”。成功继承 ID 后重置为等级 1、经验 0，保留主卡已学槽位门槛。不能照预览直接复制材料的等级和经验。原 PC 本轮用 4 级材料，实得 1 级技能。

**本服兼容策略／待验证**：失败累计一点至十点、成功归零；原客户端能证明十点保证和点数显示，原服点数生产细节没有独立恢复。普通继承成功、失败都消耗材料和原表费用；保护材料道具、活动和其他特殊继承未接入。材料保护／全部编队页／头像／归属、主卡资格及余额均先验证，失败不改主卡技能。

| 响应字段 | 来源与消费点 |
| --- | --- |
| `isSucceed` | bundle：`DeckConflate_Skill` bool 分支 |
| `useCost.gold` | bundle：扣款增量 double |
| `removeCharacterId` | bundle：调用 `.ToString()` 与材料 ID 比较；返回字符串编号 |
| `useItems` | bundle：辅助道具处理；无道具时空映射 |
| `inheritPoint` | bundle：客户端读 double 更新继承点；生产规则待验证 |
| `destCharacter` | bundle：`setNewStatus` 读取完整主卡，包含三技能槽 |

## CG-02：技能槽稀疏回包的协议问题，已修

`CharacterStatus` 按收到的 `skills` 个数构造数组；原 `SkillConfimationWindow.setUp` 和 `SkillSuccessWindow.setUp` 固定访问 0、1、2 三项。旧服务端直接返回只有槽 `1` 的存档，数组仅一项，和这两处直接索引冲突。

`decks.character_wire` 统一在武将列表／选择／头像／仓库读接口及养成结果补齐三个槽，空槽只给原消费者支持的 `id="empty"`。保留实际槽号，不给存档塞假技能，也不重写原有技能。此问题有直接源码证据；没有声称本次先复现了崩溃，修复后的原 PC 确认和成功窗口均已通过；仓库投影不改存档有定向回归。

## 验证

原 PC 主卡 G2／60 级、手盾壱，材料 G2／1 级、盾壱技能 4 级；原表成功率 95%，自然抽样成功。金钱 12,925→9,925，材料消失，主卡其他属性不变，技能改为盾壱／1 级／经验 0，三槽结果窗口正常。旧材料请求再次提交被拒绝，存档无变化。本轮原 PC 没遇到失败结果，失败消费和十点保证由确定性测试覆盖。

新增 12 项继承测试，覆盖成功重置等级、失败保留技能与消耗、95% 边界、十点保证、条件／兵种／品阶、空槽与未习得、材料保护和全部编队、仓库重复身份、余额、并发争用、保存冲突、三槽投影不改存档和重登读回。
