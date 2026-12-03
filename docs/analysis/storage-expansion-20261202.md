# S06.3 武将与武具扩仓

## 原版证据与本服设计

- 日服 2013-10-31 的运营公告确认，编成页「上限拡張」出售武将携带上限 +500 的 10 日／30 日服务。到期回落，已超限持有的武将仍可使用。公告未列小判价、待命室／武具仓上限或扩仓券。按「武将枠」「装備枠」「保管庫」检索时，指定 Wiki 无法访问。4Gamer 的开发者访谈确认了武具系统的推出。巴哈姆特新手指南提到小判，未能核实扩仓价格。 [运营公告](https://www.gamer.ne.jp/news/201310310072/) · [4Gamer 访谈](https://www.4gamer.net/games/150/G015000/20131007059/) · [巴哈姆特新手指南](https://forum.gamer.com.tw/Co.php?bsn=22241&sn=4031)
- 离线查看了 GAME Watch 的日服编成截图和巴哈姆特玩家的武将详情截图。前者右上显示「武将数 24/300」，而同篇报道写开服初期 350，与本机较晚的 PC 表也不同。后者可核对编成布局，未找到可确认价格的购买弹窗截图。截图只作参考，未入库。 [日服编成截图](https://asset.watch.impress.co.jp/img/gmw/docs/568/916/oni_07.jpg) · [GAME Watch 报道](https://game.watch.impress.co.jp/docs/news/568916.html) · [巴哈姆特截图](https://truth.bahamut.com.tw/s01/201302/2eb0dfe99e95d9dd6b7311ef969a84e4.JPG)

| 本机原表或反编译证据 | 核对结果 |
| --- | --- |
| `playerLevel.json`、`defines.json` | 武将携带基本上限 1 级 400、100 级 600。武具基本上限 100。待命室基本上限 100，转移间隔默认 3600 秒。 |
| `enlarge_character_limit.json` | `enlarge_0001`／`0002` 武将携带 +500，分别 10 日 108 小判、30 日 268 小判。`enlarge_0004` 待命室 +1000，30 日 268 小判。`0003` 待命室 10 日 70 小判，表内禁用。 |
| `enlarge_equip_limit.json` | `enlarge_0001`／`0002` 武具持有 +500，分别 10 日 200 小判、30 日 500 小判。该 PC 的扩仓窗口只加载武将表，未找到武具扩仓请求方法或单独的武具待命室。 |
| `DeckAddMaxCharacterWindow.cs:75–120`、`DeckAddMaxCharacterObject.cs:23–62`、`deckMessage.json` | 确认窗口展示有效期、扩充数量和容量／小判前后值，余额不足或已有有效同类扩充时禁用购买。`DeckAddMaxCharacter.cs:176–211` 显示到期时间。 |
| `WebApiClient.cs:1333–1375`、`DeckAddMaxCharacter.cs:141–172`、`UserStatus.cs:366–414`、`DeckScene.cs:132–149` | 武将两条购买请求均为 `token`、`enlargeId`。携带回调读 `possessionLimits.character` 的 `base/credit/creditExpireAt/result`，待命室回调读 `StorageInfoHash`。回调会本地扣小判。购买弹窗的「已追加上限」会使用增加量。 |
| `item06.json`、`potion.json`、`item01`–`item16` | 未核实原版扩仓券、领取方式及使用请求，均待验证。 |

以本机表的原始价格和有效期处理付费。每类同时只允许一项有效扩展，按原窗禁购逻辑处理。由此计算本服最大有效容量为武将携带 1100、待命室 1100、武具持有 600。武具购买路由、三种券、券的使用路由和仓库减量恢复策略均为本服兼容设计。原服同类续购、武具与待命室到期后的服务器细则待验证。

本机 `enlarge_character_limit.json` 的 SHA-256 为 `4df83a70f9046f129e4153598b3229d331b7453800e523077c51a20b48e3d78a`，与仓库的原表盘点一致。武具表 SHA-256 为 `e0fb73a76948cd14aae3d6044c3cde0e9ba67adfc87c34565d0592c9492c9290`。本机票券表经 `itemMessage.json` 仅能确认「票券1」至「票券10」，没有扩仓用途证据。

## 接口与结算

| 请求路径 | 业务参数 | 读回 |
| --- | --- | --- |
| `deck/enlargeCharacterLimit` | `enlargeId` | `possessionLimits.character` |
| `deck/extendCharacterStore` | `enlargeId` | `deck/getCharacterStoreInfo` 同形仓库信息 |
| `deck/enlargeEquipLimit` | `enlargeId` | `possessionLimits.equip`、剩余小判 `credit` |
| `deck/useStorageExpansionItem` | `itemId` | 该券剩余数量 `amount`、`possessionLimits`，待命室券另带仓库信息 |

所有写入凭本人已建角会话和 32 位小写十六进制 `operationId`。兼容 PC 在请求重试循环前生成标识，新意图换标识。扣款／扣券、扩展位、到期时间和操作收据共用既有存档 CAS。已提交的同标识请求应刷新状态，同标识改参数拒绝。原 PC 两条购买接口在拒绝时用 `errorReason` 阻止本地扣款回调。收据使用既有 `cardGrowthOperations` 的 1024 条上限，无自动淘汰。

扩仓券的本服物品 ID 为 `storage_expand_character`、`storage_expand_store` 和 `storage_expand_equip`。每次消耗一张，分别对应武将 10 日、待命室 30 日和武具 10 日的商品位数。通过已有物品交付层补发，合并后的批次验收可在既有本地测试服用 `debug/addItems` 备券。自然产出与原生界面仍待接入。

到期秒仍有效，下一秒恢复基础容量。旧存档的有效加成超过已核实商品位数时，读回和后续保存按该上限裁切。加成位与到期时间缺项的旧存档按基础容量读取，涉及该扩仓的写入拒绝。卡片实体及保护、编队引用保留。现有武将／武具新增路径按实时容量拦截或按原路径保留待领。超限的仓库侧可通过合规转移严格减量，对侧仍须容纳净转入。已存在的开仓间隔、保护卡和编队引用校验继续生效。

## 验收指路

29 项定向回归通过，覆盖正常注册、原价与库存扣减、重登读回、过期后重试、同标识并发、双实例 CAS、保存失败、禁售、旧容量裁切和超限转移。兼容客户端待批次回归，本批没有操作本地测试服或云端。 [扩仓测试](../../tests/test_storage_expansion.py) · [仓库转移](../../tests/test_card_growth_services.py) · [C# 标识钩子](../../tests/test_growth_client_identity.py)

批次回归先用含 `PrepareMutation` 的 PC 在编成页验武将和待命室购买，核对弹窗价格、余额、期限、重登和拦截后状态。武具与券用 [协议参数](../api_schema.md) 重放，检查 `common/getPlayerParams`、`deck/getDecks` 和仓库读取，再验到期后的库存保留、超限拒绝与减量转出。
