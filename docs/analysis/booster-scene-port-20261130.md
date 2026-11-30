# 城下町卡包场景移植

`boosterPack` 使用主场景 `99ecf87ec471b94103b1db9e256eb5ad.unity3d` 和预制件 `19d6e77ab3d1da9265329d94e7c163b3.unity3d`。两份输入的 SHA-256 均与 [PS3 资源台账](full-media-20261115/packages.tsv) 一致。旧归档中放在 PC 路径下的同名包也是 PS3 字节，PC WebPlayer 需要小端的平台 7 版本。

转换保留原场景及 PC 可绑定组件。共享材质、贴图和着色器依赖按引用收集，两个包中的私有资源文件使用不同名字，避免 Unity 将它们与其他场景的副本混用。五个 PS3 专用奖品列表组件因 PC 程序集无同名类而跳过。主场景中的 `SceneResources.assetFileName_` 仍为 `boosterPackAssets.unity3d`，预制件查到 `boosterObject`、`boosterPackImage`、`specIcon` 和 `BoosterResultItemObject`。

## 修复与原版依据

| 现象 | 原因与处理 |
| --- | --- |
| 关闭购买小判弹窗时索引越界 | 实机日志 746–757 行对应 `BoosterPackScene.setCreditAndCharacterNum` 再调用 `BoosterPackObject.setUp`。原版只在 `setUpBooster` 初始化时检查 `ids_.Count`。现在刷新、前后切换均先检查当前索引，场景未初始化时也能安全刷新页头。 |
| 弹窗日志报 `MaskCamera is null : UICamera` | 场景包只有启用的 `MainCamera`。保留现有相机查找，在 `boosterPack` 找不到指定相机时使用场景的 `MainCamera`。 |
| 原生页无活动 | 原表 69 期已过期。F8「开启经典卡包」给当前角色开启每轮限 20 抽的本地活动。原生消费 `pack10002`（天下布武·壹），仅在场景内的结束日期过滤应用本地覆盖。标题、说明、价格和单抽／十连控件继续读取原表与原组件。只有一包时切换按钮灰显。 |
| 卡包封面和详情缺档 | 本地原封面包及 HTML 详情路径返回 404。封面位置使用奖池中现有的 `chara1_00344_01` 武将图，详情和测试小判提示使用原生消息窗。4 名已批准的武将缺可用的 G1／服装图，本地原生池使用其余 23 名，F9 保留原本的 27 名范围。十连结果缩略图使用本机已校验的 `_1_02` 贴图。 |
| 原生购买需要幂等编号及收件箱分支 | `WebApiClient.httpCall` 加入 `operationId`，原重试沿用同一编号。服务端按原价格列核价，发卡沿用 `CardChannel.PAID_PACK` 和经典 BP 固有技白名单。直接入库时，以实例 ID 顺序绑定十连卡面与奖品。剩余仓位不足时整笔奖品投递同一收件箱包裹，原生窗口显示投递提示，页头继续刷新小判及武将数。票券按钮在该本地活动隐藏。 |

`getRemains` 的 `remains.busho/item`、`creditStepCount.singleRange/giftRange`、`receivedGiftExtra`，以及 `buy` 的 `boosterPackId/items/characters/extraItems/toInbox/remains/credit/creditStepCount/receivedGiftExtra` 来自原 PC 请求和回调（bundle）。`localBooster.id/limit/items`、`operationId`、20 抽上限、均匀抽样、一次购买升一阶和容量溢出的规则为本地兼容。历史排期、原服掉率、阶次阈值与错价码数值待验证。库存不足的收件箱包裹保留经典 BP 来源，领取时继续按现有发卡规则生成实例。

## 本地验收记录

- 旧客户端日志已观察到 `politic → boosterPack`、`getRemains` 及 `boosterPack → politic`。新补丁的遮罩、空活动、结果演出和回城待原 PC 批次实机回归。
- 使用已登录角色在本地 80 端口重放。关闭状态、开包后 23 名武将、错价拒绝、单抽 25 小判和十连 250 小判均符合预期。剩余次数 `20 → 19 → 9`，增加 11 张武将，奖励与实例顺序一致。两次同编号重放余额、卡片与剩余次数保持相同。测试抽卡已撤回，余额、库存及收件箱恢复，保留请求号防重记录。满仓分支通过定向测试。
- 两个已安装场景包读回通过。主场景 352 对象、868 处引用，预制件 2894 对象、11394 处引用。原移植记录中 60 张贴图的解码像素与输入一致。23 名测试武将的演出图与结果缩略图由本地 80 端口下发并读回。新主包验证 15 处原生调用点，Cecil 对照保留 26913 个其他方法。
- 91 项定向测试全部通过，覆盖原表、真实客户端包、满仓、幂等和安装回退。新服务端和客户端已安装到本地，80、18081、18082 均通过同一 `local-test` 实例健康检查。

用 `tools/dump_booster_scene_layouts.ps1` 从已提取的 PS3 和 PC 程序集生成两份布局。`python -m tools.port_ps3_booster_scene --help` 列出转换所需的原包、PC 原主包、全局包、场景模板和引擎内置资源。使用 `python -m tools.build_debug_surface --upgrade --native-booster` 从当前本地客户端另生成 `app.unity3d` 和 `app.manifest.json`，放到同一候选目录。

首次安装用 `python -m tools.manage_booster_scene install --candidate <candidate>`。已装本分支初版的环境用 `update --candidate <candidate>`，先校验两份已装场景包，再只换主包及演出校验清单。`rollback-update` 撤回这次主包更新，`rollback` 撤回整套场景。安装和回退后重新打开本地客户端。
