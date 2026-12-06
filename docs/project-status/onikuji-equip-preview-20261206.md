# 鬼签奖品图标与武具原生预览

本批基线为合入 #237、#238 的 `3d3ffb5`。客户端待批次回归。

## 主包与供表

- 鬼签道具与武将结果页复用各自图标节点上的 `AsyncLoadSprite`。加载前清除旧请求和共享材质，原有回调完成纹理调整后恢复 `MeshRenderer` 和 `SimpleSprite` 的可见状态。第三方离线参考提供两处重载的补丁证据。构建从本服在用 `legacy720` 主包开始，仅替换 `Assembly-CSharp.dll`，逐方法对账确认原版及已叠加的其他方法保留，再检查原 Unity Mono 对两个重载和两个回调的 JIT。编成翻页和 LRU、资料馆十阶按钮及 720p 去顶栏沿用在用客户端叠加版本。
- **bundle**。`DeckScene` 查询 `onoff_table.equip`，`OnOffTableAccessor` 根据 `enable_type.open` 选择开关列。供表仅打开这一列，读回核对所有其他 Unity 对象原字节，延续此前 G7 及活动表。服务端 `equipSkillLot.json` 从同包 TextAsset 提取，校验 64 条归档表的既有 SHA-256。库存和进化继续使用实例六槽及 `learningSkills`。
- **bundle**。`DeckMake.deckSave` 读取 `equipDeckWarning.0=failedCharacterGrade`。装着门槛取 `equip.equipGrade`，与武具本身品阶分开。保存仍采用现有归属、引用及持久化路径，品阶不足时原生回调显示提示，适用的战斗与生产按各自既有装备资格检查。

## 资源与复现

- 第三方离线参考提供 475 个武具图包与 52 个 `item16` 图标包。按 `EquipTableAccessor` 的 `images_品阶`、`ItemsTableAccessor` 的 `iconName` 和原客户端哈希规则定位，逐包核验索引 SHA、UnityWeb v3 PC 布局、预加载指针和 Texture2D 名称。沿用本服已有资源，缺少的 G1 卡面与武具技名牌由 #228 已核对的 COMPAT 交付补齐。合计分期覆盖 72 件 G1（含既有桔梗）、47 件 G2–G10 和 117 个武具技名牌。其余高阶卡面及 20 个未在第三方批次提供的 `item16` 图标待补。第三方图包来源标注为兼容素材，原厂美术待验证。
- 离线构建用 `python -m tools.build_onikuji_equip_client --help`，传入本地实际下发的主包和供表及会话外核验的 SHA-256。重封保留 UnityWeb 容器版本与 LZMA 明确长度。武具媒体用 `python -m tools.stage_equip_preview_media --help`，传入只读参考索引目录、本服运行表和 [#228 离线交付清单](../analysis/equip-bundles-offline-manifest-20261202.json)。两条命令分别生成可核对的 SHA 清单，二进制留在本地。
- 本地发布时先备份待替换的在用主包和配套清单，再成对更新主包和供表，更新入口包版本及供表 revision。只补空缺资源路径，复核 HTTP 响应 SHA 后留存本地发布记录。回退时按记录恢复本批替换前的原件和配置，对本批新增资源先核对 SHA 再清理。

## 实机验收

1. 重开默认 `legacy720` 客户端。鬼签抽到道具和武将后在结果页来回翻页，确认两种图标均显示且无上一页残影。
2. 进入「编成」武具列表，打开武具详情和强化预览。抽查 G1 与高阶图、锁定／开眼槽和三围。保存低于与达到装着品阶的两种编队，确认提示差异和重新进入后的读回，再按 [S06.4 武具进化](../analysis/equip-skill-lot-wireup-20261202.md#验收路径)核对开眼。
3. 资料馆检查两排十阶按钮，编成检查翻页及小卡翻面，确认同一主包的既有行为。
