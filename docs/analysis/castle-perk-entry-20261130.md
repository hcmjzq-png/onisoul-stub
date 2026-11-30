# 城下町特典入口修复

11 月 30 日 14:38，本地 Unity 日志在点击后记录 `scene change: politic->boosterPack`。它随后反复请求 `/client/pc/jp/assets/scene/99ecf87ec471b94103b1db9e256eb5ad.unity3d?r=420`，本地代理持续收到资源 404，窗口停在黑色过渡画面。预期的本地文件为 `assets/pc/bundles/scene/99ecf87ec471b94103b1db9e256eb5ad.unity3d`。已在本地 RPCS3 原始资源目录核对同名 PS3 包的 SHA-256，符合[资源台账](full-media-20261115/packages.tsv#L329)。当前 PC 资源目录缺少可加载的场景包。

客户端补丁从 `PoliticButton.gotoBooster` 的切场和拖动检查之后接入。已校验本地测试服身份时，入口留在城下町，打开原有 F9 卡包兼容面板。面板读当前角色的卡包及单抽价，关闭或按 Esc 回到城下町，未开放卡包时显示空状态。购买继续用 `politic/boosterPack/buy`，复用现有测试奖池、价格校验和单次意图编号。`debug/localPlayerTools` 的 `packName` 和 `price` 沿用 [API 字段标注](../api_schema.md)。个人页的活动序列号是另一入口。

## 验收与回退

- 在当前下发的 PC 主包上用 `tools.build_debug_surface --upgrade` 构建，校验切场守卫、分支及再次升级，保持 24 个其他包内条目。安装回退 15 项、付费卡包 8 项、本地工具 6 项、真实主包传输接线 1 项通过。
- 已用 `python -m tools.local_debug_surface install --layer castle-perk --bundle <candidate>` 安装至在用本地演出层，核对两层代理下发的包摘要。14:47 原 PC 点城下町右上「购买武将」打开「特典 · 本地卡包」，`/api/debug/localPlayerTools` 的 `packStatus` 返回 HTTP 200、`succeeded=true`。角色暂无开放卡包，界面提示空状态并禁止单抽。返回按钮和 Esc 均回到城下町。新客户端 Unity 日志没有切入 `boosterPack`。此轮实机使用只读状态，真实扣费和发卡由定向测试覆盖。原卡包场景、原活动奖池和充值规则待恢复。
- 本地回退使用 `python -m tools.local_debug_surface rollback --layer castle-perk`。回退检查当前包和备份摘要，并一起恢复演出层校验清单。云端待部署。
