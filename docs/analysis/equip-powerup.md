# 普通武具强化闭环

2026-11-25：接通 `deck/powerUpEquip` 正常无辅助道具入口。原 PC 连续两次强化1→7→10级、攻击180→201→212，扣款20＋40、两件材料消失；两次原生结果窗口和继续操作通过。MySQL、正常 `common/getEquips` 读回、旧请求拒绝及整批回退通过。

## 原客户端证据与边界

- **bundle**：`WebApiClient.cs:1168` 发送实例 `baseId`、实例数组 `materialIds`、普通 `itemId="empty"`；不是原表武具 ID。`DeckEquip_Conflate` 最多八件材料。
- **bundle**：`ConflateCharacterName.setTextEquip` 用材料 `equipLevel.materialPoint + equip.materialPoint`，Single累加后截断；没有武将的同阵营1.5倍。预览按下一等级 `equipLevel.exp` 逐级扣除经验，最高等级来自 `equipGrade.levelCap`。
- **bundle**：本级 `equipLevel.cost × 本次材料数`，原PC读取公共 `power_up_cost_coef/power_up_exp_coef`，不是凭名称改用 `equip_power_up_cost_coef`。本服目前只接受公共系数1，活动系数扣费前拒绝。
- **bundle**：原 `DeckScene.checkPowerUpCard/checkWildCard` 区分 code60000强化素材和 `65536-equipCode<10` 进化素材。强化素材可被吃，素材专用武具不可作主件，进化素材不能被普通强化消耗。材料保护、全部编队页引用和归属由服务端检查；主武具可保护或已装备。
- **支持范围**：普通成功固定rank1，大／超成功分布、活动、辅助道具、进化及技能继承不在本接口内。

## 属性规则：待验证／本服兼容策略

原表提供 `equip.growRate` 和三围Min／Max字段，但客户端不计算升级三围，只消费服务器结果。本地已查 `equip/Grade/Level`、原 accessor、强化回调和研究文档，尚未恢复原服属性结算代码。**不能把跑通结果窗口当作原服属性算法已验证。**

本服把growRate解释为每级增加初始非Add属性的百分比：倍率 `100 + growRate × (level-1)`，向下取整。第一次使用时以当前已拥有状态建立锚点；新总值=`floor(锚点非Add属性 × 新等级倍率 / 锚点等级倍率)+当前Add`。保留当前随机初值／历史品阶增益和技能、combinedPoint等字段，不按表内Min重建整件武具，也不把已包含的Add再加一次。满级剩余经验归零。这些均为明确本服策略，原服公式和取整仍待验证。

内部 `equipStrengtheningV1.<实例>` 只保存baseId、grade、首次等级和非Add三围，用精确分数计算，使整批与拆批不会逐次取整漂移；正常回包不包含该锚点。若其他路径变更品阶／三围导致锚点不匹配，扣费前拒绝，须由相应功能显式迁移。消耗材料时删除其锚点，实例退休上界继续保留。

## 响应字段

| 字段 | 来源与消费者 |
| --- | --- |
| `usedIds` | bundle：DeckEquip_Conflate核对已消耗实例，索引映射，值double |
| `usedResources.gold` | bundle：useResources从HUD扣本次增量，double |
| `addExp/addLevel` | bundle：经验和升等级数，double |
| `addParams.atk/def/int` | bundle：原生结果窗口显示本次增量；数值算法如上待验证 |
| `powerUpRank` | bundle：动画选择successRank-1，double，本服普通成功固定1 |
| `equipData` | bundle：setNewStatus→EquipStatus读取完整主件快照，含grade/level/exp、三围／Add、skills、combinedPoint、baseId |

## 事务与验证

归属、重复／主材料混用、八件上限、材料保护／编队、满级、余额、原表完整性、经验一致性和锚点均在扣费前验证。沿现有玩家锁及单次CAS保存费用、材料删除、主件成长、库存计数和锚点。原PC没有nonce，已消耗材料重试直接失败；保留 `localEquipDebugHighWater`，后续发卡不复用材料编号，不靠请求体哈希假装操作身份。

新增14项原表／定向测试全部通过：正常连续操作及重登读回、整批／拆批一致而费用按本次起始等级计算、八材料及无阵营倍率、无升级分支、封顶、保护／全部编队页、归属／畸形参数、不同品阶费用和材料等级经验、素材类别、缺表／余额／活动、保留技能及Add、并发／保存失败、编号退休、异常锚点与非法增长率。另76项受影响普通强化、库存／出售／仓库和调试装备回归通过，未重复整套游戏测试。

| 原PC正常操作 | 结果与入库读回 |
| --- | --- |
| 第一次，主武具Lv.1＋同种Lv.1材料 | 预览1→7／费用20；结果窗口显示升6级、攻击180→201，主件7级／经验0，库存3→2，金钱73,267→73,247 |
| 第二次，同一主件继续吃最后材料 | 预览7→10／费用40；结果窗口升3级、攻击201→212，主件10级／经验43，库存2→1，金钱73,247→73,207 |
| 正常读回和重放 | `common/getEquips` 整份与SQL一致；两条旧强化请求均拒绝，完整玩家存档不再变化 |
| 整批回退 | 只撤本批装备、金钱、库存数及成长锚点，相关字段先比较再逆向恢复；原装备0、金钱73,267、20张武将、编队、道具和其余进度均恢复；完整差分只留版本号和装备编号上界12 |

原PC请求／响应、完整检查点和回退证据留在既有runtime私有备份，不提交账号或token。刷新同一个本地客户端后，原生主城HUD显示73,267；进入编成的正常 `common/getEquips` 返回空表，装备页显示0/100，原20张武将保留。

## 资源单列

旧记录A-002的 `equip/495eef2287eebf2710e92b3a44776711.unity3d` 缺失会影响卡面及强化动画取得主卡纹理。本轮检查现有PC包和E盘既有美术目录，未找到 `equip_00001_01` 对应图；直接生成一个带COMPAT标识的剑形兼容图，未将其他武将图冒充武具。

`tools/build_equip_compat_media.py` 使用既有单纹理PC模板、校验输入SHA256、原媒体转换器、唯一archive和原生逻辑名，读回核对尺寸／平台／索引；文件独占创建，不覆盖已有原包。产物及原生加载证据留本地，生成包不入Git。原PC已正常显示，**不称桔梗原美术恢复**。这是修复已知缺包的兼容阻塞，不新增一个服务端bug，也不重复计新增缺包URL。

## 问题统计

- 功能缺口：补普通武具强化1条API，记CG-F07，不把一个新handler算成历史bug修复。
- 本轮新增正常服务端代码／协议bug：目前0类；养成已有CG-01编号复用和CG-02技能槽两类修复保持原统计。
- 原服规则待验证：上面属性曲线／取整、封顶经验；特殊成功和活动未实现。它们不能归为缺图片。
- 资源：已知A-002补兼容包1份；未新增资源URL计数。
