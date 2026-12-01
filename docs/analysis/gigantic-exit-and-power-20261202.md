# 巨恶安全退场与国家加成（2026-12-02）

## 原版证据、本服设计与兼容补丁

- **原版在线证据**。Capcom 2013-04-25 公告写明巨恶定时出现、同国协作，活动结束时按各国击破只数排行提升国力。同一公告另列参与者奖励。2014 年存档手册补证原生入口、出击及战况布局。巴哈姆特哈啦板同期翻译可交叉核对公告。`oni-soul.wikiru.jp` 返回主机默认页。已读资料未确认退场弹窗原文、国力百分比的计算基数、持续时间或多场重叠算法。 [日服公告归档](https://web.archive.org/web/20130530180256/http://cog-members.oni-soul.jp:80/sp/information/989.html) · [日服手册归档](https://web.archive.org/web/20141231113521/http://cog-members.oni-soul.jp:80/sp/manual/page104.html) · [巴哈姆特同期翻译](https://m.gamer.com.tw/forum/C.php?bsn=22241&snA=2387)
- **原版界面参考**。已查看日服大哭蟷螂与台服大菩仁活动截图，两图均可见城下町返回钮、合战入口、讨伐只数与战况区。台服图展示首次出击消耗 0；两张图均为开放态，未找到未报名或休战弹窗截图。图片仅在临时目录核对。 [4Gamer 日服原图](https://www.4gamer.net/games/150/G015000/20130530100/SS/012.jpg) · [巴哈姆特 GNN 台服厂商稿](https://gnn.gamer.com.tw/detail.php?sn=87044) · [台服原图](https://p2.bahamut.com.tw/B/2KU/65/0000882365.JPG)
- **本机原表与 PC C#**。原始提取的 `giganticRaidBossCountryRank.json` 与仓库副本 SHA256 相同（`5bc2203d4e2e592cbee7016ce94729b0ca68b39c9df605cdf2b5624f6173bdf5`）。47 行只有 `id/gain`，第 1、2、3 名分别 30%、25%、20%，第 4–10、11–30、31–40、41–47 名分别 15%、10%、5%、3%。`GiganticRaidBossResultRenderer.cs:30–37` 将 `gainRatio` 格式化为百分比文字。`MightOfNationDialog.cs:134–175,337–350` 读取绝对国力，供纳回调以 `gainPoint` 更新本地显示。石高另外读取，作为供纳上限来源。`PoliticEventGiganticRaidBossButton.cs:76–155` 隐藏未参战者的休战／结果入口，已参战进入 `pause` 时显示结果开放时间。`giganticRaidBossScene.cs:53–98,115–135,255–275,428–435` 在活动缺失时一直等缓存，报名回调忽略结果，战况直接读成功字段。`:186–195` 的原生计时退场在载入背景后才启动。
- **本服设计**。国家加成以冻结的击破只数排序，读取 47 行表十进制百分比。加成期和国力基数属于本服规则，见下文。
- **兼容补丁**。原 PC 回调需显式识别拒绝才能平稳回城。采用服务端可恢复拒绝和限定于巨恶场景回调的离线补丁，客户端待批次回归。

## S10.1 拒止退场

`entryGiganticRaidBoss` 和 `getGiganticRaidBossInformation` 的可恢复拒绝回 `succeeded=false`、`recoverable=true`、`errorCode`、`message` 和 `sceneExit=politic`。拒绝信封移除成功占位战况，认证失败沿用原 `errorReason` 路径。无 `eventId` 的原生战况请求在出击截止（结束前 10 秒）停止进入战况成功分支，明确指定本人的旧场次仍可读历史战况。状态查询沿用原活动对象有无和 `open/pause/close` 语义。

离线补丁只在巨恶场景的状态、报名、初始战况、战前复核、再查询五个回调前增加守卫。拒绝时终止场景协程，等待当前切场完成，清理巨恶和炮击缓存，用 `StreamingSceneChanger` 返回 `politic` 并提示。状态缺失、休战和活动结束使用本服提示文字。正常回调原逻辑继续执行。

### 离线复现与回滚

从选定旧包离线提取 `Assembly-CSharp.dll`，保留原包、副本和 SHA256。以其同包的 `mscorlib.dll`、`UnityEngine.dll` 和 `Assembly-CSharp.dll` 为引用，用 .NET Framework C# 编译器以 `/noconfig /nostdlib /target:library` 编译 `tools/client_gigantic_scene_exit.cs`。用同一编译器以 Mono.Cecil 为引用，把 `tools/patch_debug_surface.cs`、`tools/patch_gigantic_scene_exit.cs` 编译成工具。将原 DLL、编译出的辅助 DLL、独立输出目录中的 `Assembly-CSharp.dll` 按顺序传给工具。工具拒绝覆盖输入目录或已有输出，并核对五个回调和其余方法指纹。定向测试 `tests/test_gigantic_scene_exit.py` 的三个 `ONISOUL_GIGANTIC_EXIT_*` 路径参数可复现补丁、读回和旧 Mono JIT。

本轮交付补丁源码，供 owner 合批后按现行客户端包号重做离线候选。未来另行获准试装时，安装前记录当前活动包哈希和原文件。回滚时按安装前备份原样恢复整个活动包并校验哈希，服务端改动可回滚本 PR 提交。本轮服务与客户端安装状态均未操作。

## S11.1 国家加成

- `settle_due` 在闭场冻结中按击破只数排名。击破只数为当前阶段减一，加上终阶段 HP 归零的一次。零击破无名次，同数按竞赛排名 `1,1,3`。活动既有国家贡献榜仍按贡献分，战果的 `countryRank/gainRatio` 改由击破榜及该场冻结的 47 行原表获得。
- **本服设计**。有效期 `[close, close+24h)`，以实际闭场时刻固定。延后结算只能在剩余窗口显示生效。重叠时同国取百分比最高的一场，同百分比优先最近闭场，再按场次顺序取最新。其它活动额外奖、贡献分、采购、个人供纳、建筑石高和供纳上限沿用原链。旧 `pendingIntegration` 记录按已冻结的国家战况只读重投影，旧发奖收据继续有效。
- 现有已启用的本地 `gold-only` 国力期提供可信基数。按角色真实国家复用同一场次权益，国家总供纳加 `floor(国家总供纳 × gain / 100)`，国家排名分同样以其自身累计基数计算。查询在同一个只读快照取国力账本与巨恶场次。正常供纳的扣费、个人计分、幂等收据沿用既有事务。加成只计算视图，无持久分数增量。完整正式国力生产、官位、国技与城建生产倍率依旧待恢复。
- 供纳响应中的 `nationalPower` 是服务端绝对值。原 PC `MightOfNationDialog` 的供纳回调把 `gainPoint` 加到本地显示。加成切换或取整边界时，重新打开国政摘要可读取绝对值。本批只有巨恶场景兼容补丁。

## 客户端待批次回归

在批准同步后的既有 PC 端，分别看正常首次报名和出击、未报名直接战况、休战或切场边界、提示后回城及下一场重进。核对拒绝时未扣战点，已报名角色仍可看期末结果。用实际击破成绩和已有金钱供纳期，对照结果百分比、同国国力摘要与排行榜，核对跨期过期、重叠择高及零击破。自然闭场须由现有 `settle_due` 命令冻结后才有权益。
