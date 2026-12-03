# S09.3 全服玩家搜索与公开访城

## 原版资料、截图与 PC 协议

- **日服操作。** Capcom《コミュニケーション》手册存档的第 1–2 页由日本特许厅裁决节录。城下町底栏打开好友列表，再进入搜索，结果显示肖像，申请须经过确认。Capcom 制作人确认可以跨国搜索、加好友和访城，且有供好友点击的建筑。参见[手册节录第 19–20 页](https://www.jpo.go.jp/system/trial_appeal/document/info-shinketsu-eiyaku-backnumber/2017_700891_j.pdf#page=19)、[4Gamer 制作人访谈](https://www.4gamer.net/games/150/G015000/20120419048/)和[Famitsu 制作人访谈](https://www.famitsu.com/news/201204/19013389.html)。
- **界面参考。** 4Gamer 第 008 图显示底栏好友入口与为来访玩家布置的城；GAME Watch 的实机截图显示好友城的左上城主资料、建筑和右上返回按钮。巴哈姆特官方报道图为台版 Android 城下町，仅供场景参考，另有玩家指南记录底栏好友入口。截图在临时目录核看，仓库保留链接。[4Gamer 图 008](https://www.4gamer.net/games/150/G015000/20120621103/screenshot.html?num=008) · [GAME Watch 访城图](https://asset.watch.impress.co.jp/img/gmw/docs/568/916/oni_33.jpg) · [台版截图](https://p2.bahamut.com.tw/B/2KU/11/0000978611.JPG) · [巴哈姆特玩家指南](https://forum.gamer.com.tw/Co.php?bsn=22241&sn=4031)
- **资料缺口。** 检索了 wikiru 的「フレンド」「プレイヤー検索」「城下町訪問」，站点返回默认占位页。官方手册的 Web Archive 原页未能读取。4Gamer 玩家回顾提到还有其他看城方法，具体入口和权限待验证。未找到可核看的原版搜索框截图、原服匹配与分页算法或陌生人助产规则。[wikiru 入口](https://oni-soul.wikiru.jp/) · [手册存档入口](https://web.archive.org/web/20130109014517/http://cog-members.oni-soul.jp/sp/manual/page54.html) · [4Gamer 玩家回顾](https://www.4gamer.net/games/150/G015000/index_userreview.html)
- **PC 静态证据。** `FriendSearchWindow.cs:94–154` 通过 `WebApiClient.cs:2658–2665` 发送 `friend/findFriends`。名字模式传 `conditions.playerName`，条件模式传 `country`、`level` 和 `habit`，另有 `recommend`。名字输入框最多 10 个 UTF-16 单元。`FriendListWindow.cs:60–105` 枚举裸玩家表，`FriendData.cs:43–55` 读取姓名、国、等级、头像、品阶和关系。原 PC 每屏显示 8 项，搜索结果可进资料／申请，也可直接访城。`FriendListResultWindow.cs:57–74,141–153` · `FriendListWindow.cs:120–140`
- **PC 权限线索。** `PoliticUserInfo.cs:94–125` 以 `status == "ok"` 判定好友。`PoliticFSMFriendMap.cs:52–78` 有独立的非好友访城演出。`Politic.cs:312–351` 依次取 `getFriendMapData2`（初始 `mapId=-1`）与 `visitFriendMap`，读取两类助产次数、地图和小姓。`PoliticMenuWindowF.cs:97–115` 按剩余额度启用加速。`mypageCastleTownUpdate.cs:50–66,127–145` 的 `setGuestMap` 用于选择默认接待地图，现有证据未显示隐私开关。协议索引见 [api_contract.tsv](api_contract.tsv)。

## 本服规则

- `friend/findFriends` 需要已建角会话。名字搜索按原字符区分大小写，默认前缀匹配，`conditions.match="exact"` 可精确匹配。按国家使用 `type="condition"` 和 `conditions.country`。条件页的等级按本服范围筛选，`near` 为上下 5 级，`higher/lower` 为严格高于／低于。实际习惯按已保存的个人资料匹配，`habit0000101` 为原表无偏好。推荐使用同一目录的有界结果。
- `conditions.page` 从 1 起、最多 100，`pageSize` 默认为 64、最多 64。原 PC 不发送这两个参数，在首次回包内按每屏 8 项翻页。以存档二进制名字索引排序并绑定 SQL 参数，通配字符按字面处理。自己、未建角记录和空白名字不占页，畸形的旧头像、资料或关系记录在投影时跳过。输出以玩家 ID 为键，无结果回空表，字段见 [协议说明](../api_schema.md#2026-12-02-s093-玩家搜索与公开访城)。
- 有效角色的主城默认可公开参观，内部存档 `publicVisit: false` 可关闭陌生人访问。该字段没有原 PC 对应设置页，`setGuestMap` 仍是默认接待地图的原版入口。公开访城仅支持初次默认选择 `-1` 或明确主城 `0`，回包包含地图、已部署建筑和小姓。公开视图没有生产详情、助产额度或访城奖励，也不写双方存档或重启城主生产。
- 生产配方查询、助产收获与加速要求双向已接受好友，目标建筑必须部署在主城。服务端在同一有序双角色锁内判定关系并结算，好友申请待接受、关系单边损坏或已解除均不授予助产权限。关闭公开访问时，双向好友仍可访问。

## 验证与验收

- 本地仅跑 `py -3.12 -m pytest -q tests/test_social_services.py tests/test_friend_production.py tests/test_research331_e_i_adapter.py`。覆盖名字／国家、关系回包与申请、分页、绑定参数、只读投影、待接受与私城拒绝、好友收获与并发。真实 MySQL 集成用例依既有开关跳过。
- 原 PC 待批次回归。用两个不同国家的既有角色，在好友窗口按名字及国家查找，从结果直接进入主城并返回。确认此时助产不可用。提交并接受好友申请，重开好友窗口、重新访城，再确认配方查询及助产。最后解除关系并重新搜索，公开城应恢复为只读。私城拒绝和存档不变核对服务端定向断言。
