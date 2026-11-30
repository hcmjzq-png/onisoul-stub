# 城下町卡包场景移植

`boosterPack` 使用主场景 `99ecf87ec471b94103b1db9e256eb5ad.unity3d` 和预制件 `19d6e77ab3d1da9265329d94e7c163b3.unity3d`。两份输入的 SHA-256 均与 [PS3 资源台账](full-media-20261115/packages.tsv) 一致。旧归档中放在 PC 路径下的同名包也是 PS3 字节，PC WebPlayer 需要小端的平台 7 版本。

转换保留原场景及 PC 可绑定组件。共享材质、贴图和着色器依赖按引用收集，两个包中的私有资源文件使用不同名字，避免 Unity 将它们与其他场景的副本混用。五个 PS3 专用奖品列表组件因 PC 程序集无同名类而跳过。主场景中的 `SceneResources.assetFileName_` 仍为 `boosterPackAssets.unity3d`，预制件查到 `boosterObject`、`boosterPackImage`、`specIcon` 和 `BoosterResultItemObject`。

## 在用客户端

开启原生场景构建后，城下町「购买武将」走原 `PoliticButton.gotoBooster` 切场。卡包页启动时继续读取 `politic/boosterPack/getRemains`。原表 69 期活动已过期。已开启的本地测试卡包仍通过 F9 操作，避免把测试奖池加入原活动表。

两个输出均通过 PC 类型树、脚本绑定和全部对象引用读回。主场景 352 对象、868 处引用，预制件 2894 对象、11394 处引用，两份主文件中 60 张贴图的解码像素与输入一致。已由既有本地 80 端口下发两份包并验证摘要，原 PC 加载及回城待验。17 项安装相关测试和 1 项真实主包检查通过。

用 `tools/dump_booster_scene_layouts.ps1` 从已提取的 PS3 和 PC 程序集生成两份布局。`python -m tools.port_ps3_booster_scene --help` 列出转换所需的原包、PC 原主包、全局包、场景模板和引擎内置资源。使用 `python -m tools.build_debug_surface --upgrade --native-booster` 从当前本地客户端另生成 `app.unity3d` 和 `app.manifest.json`，放到同一候选目录。

`python -m tools.manage_booster_scene install --candidate <candidate>` 先安装并校验两份资源，再启用原生客户端。`python -m tools.manage_booster_scene rollback` 先恢复原客户端与演出校验清单，再移除摘要一致的两份新包。安装与回退后重新打开既有本地客户端。云端待部署。
