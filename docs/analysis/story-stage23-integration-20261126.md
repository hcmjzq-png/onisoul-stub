# 巡检第2.2＋2.3步合体构建与同步

本候选从main `31d89d32061ca12cd2ab9ee163d839a66ea8c5a7`构建，包含已合并PR #128与#129；交付20份中文脚本和47份真图视觉替补，并沿用2.2奖励后端、app、13份原图奖励包及537份可撤回COMPAT奖励包。全部输出只在审阅目录；本地运行目录、数据库、客户端GUI与云端均未操作，客户端待合并后批次回归。

## 已接线内容与来源

- `build_patrol_story.load_story_source`默认读取`story-patrol-s23-inputs.json`，由该清单加载对白、视觉数据；显式旧`patrol-story.json`仍可重现旧稿。输入稿件保持原文，不回写`@`或更改其历史阶段标记；生成交付manifest明确`runtime_integrated: true`。
- `episode/chapter`直接投影为运行时`chapter/area`，采用原`script_name`和`boss_table_key`，不交换编号。20章共474页：428个P ID消息、7个选择页、39个战斗注释。中文正文为`author_completed`可替换补写稿，不是原版逐字转录；结构及身份为既有录像证据，怪物身份来自bundle。
- 正文与姓名分别取`text_cn`、`display_name`；仅在原生JP字符串表写入一次`@`。角色查找仍使用稳定角色ID，中文名改变不影响立绘。原稿121页`show_name=false`保持原意，其中39战斗注释不输出、7选择页输出选择控件，实际428条正文中75条旁白隐藏姓名。
- 5条启用分支只生成已录制按钮并跳到`branch.target`，不另播`result_text_cn`；10条未验证分支不生成可点选项或跳转。`E01-C02-P007`、`E01-C04-P019`各生成单个“继续”按钮，跳入记录的后续页。
- 战后分界取最后一个`battle_annotation`之后的位置，因而`E01-C07-P013`虽是`ending`也会播放。39页注释均不增加战斗；真实探索步数、途中小怪和末格Boss仍由既有服务端事件决定。
- 2.2恢复前导、整个探索／战斗分派块及结算尾部与旧编译结果逐节点一致。保留获得物弹出、四格点亮、五态恢复、付费步进，以及`no_points`先停止自动、显示一次点数弹窗、再回`wait_step`等待新输入；覆盖手动／简易／完全自动20×3条路径。奖励后端没有新改动，沿用2.2既有MySQL证据，不重复第三轮20章连推。

## 真图重封与新发现的清单冲突

47份包为22 cch＋25 qbg，保持每个`requested_asset`原逻辑名及UTF-16LE MD5文件名。只替换原请求模板的Texture2D；AssetBundle和其余非纹理对象逐字节保留，RGBA32输出与源像素经过声明色调后的像素完全一致，不增加有损压缩。每包已反读确认可见像素、`alpha_max > 0`、逻辑名和输出路径；11条`use_original_bundle`没有重封或写回。

发现原清单13条色调中，`qbg4_0339_01`既标`use_original_bundle`又要求洞窟色调；47个待重封包内实际只有12条非中性色调。为同时满足“11原包不动”和13条色调，编译器将该原名的页面引用复用为`qbg3_0118_01`：二者底图都为`qbg4_0339_01`，色值同为`[0.55,0.58,0.65,1]`，最终像素等价，不增加第48包。13条色调由12个烘焙替补＋1个等像素引用覆盖，包含3条夜色、10条洞窟；所有cch色值保持1。交付manifest同时记录`requested_asset`、`source_asset`、`runtime_asset`、真图来源、局限、回退说明及摘要，不把替补外观称为对应原人物找回。

`E02-C10-P020`的刻意黑底按原稿撤下背景及人物，无缺背景报错。原生模板／布局没有新增合成人偶或空气图。

## 实际验证及复现入口

已执行以下流程，路径仅以私有操作参数传入；逐包摘要与门禁结果见[脱敏构建记录](story-stage23-integration-20261126.json)。

```powershell
python tools/build_patrol_story.py --assets <asset-root> --stage-scripts <review>/scripts --stage-visuals <review>/visuals
python tools/verify_story_combo.py --assets <asset-root> --review <review> --report <review>/native-readback.json
python tools/verify_story_s23_content.py --assets <asset-root> --inventory
python -m unittest discover -s tests
python tools/contract_check.py
python tools/check_public_config.py
python tools/check_public_config.py --staged
python tools/package_story_s22_s23_combo.py --stage22 <stage22-review> --combo <review> --commit <full-source-sha> --out <review>/story-s22-s23-combo-delivery.zip
python tools/sync_story_combo.py <review>/story-s22-s23-combo-delivery.zip
```

真实资产预检：完整原目录169包／106个独立包、844行questCharacter、56个catalog源图均与原证据一致，0 issues／0解码失败。原目录仍有47份透明包，因为本轮严格不安装；合体交付47份替补反读全通过。不能将源目录的125真图＋47透明观测误报为已安装零透明。

奖励预检复用生产TableCatalog、真实本地表及2.2审阅图标目录：103个运行奖励来源、60项必填奖励、8个篇章奖引用＋40个话奖励引用、677种可能奖励全部可解析。两套原生URL命名空间通过真实StaticFiles与HTTP `_static_response`执行1354次写出，全部200，长度／SHA一致，0缺失／0损坏；分类123原始、17原图重封、537视觉兜底，669个唯一图标绑定。没有另启HTTP监听、数据库实例或客户端。

13项新增自动化测试覆盖编译控制流一致性、428消息、姓名／角色分离、分支单次承接、两处“继续”、第7章ending、刻意黑底、0MP失控循环反例、POSIX绝对路径、色调等价复用、真实PC纹理及非纹理对象保持，以及归档路径／摘要检查、合并前拒绝和同步失败自动恢复。真图用既有资产显式启用，未用跳过冒充通过。

## 合并后同批同步与回退

统一ZIP内`deployment-manifest.json`给出准确运行文件数、总字节数、每文件字节数及SHA-256；`sync-story-combo.py`是独立校验／同步入口。包不含QA存档、凭据、原始TGA／PNG、私有配置或整个工作目录。同步集合为：

- 2.2原有11个后端／配置文件，另附3份S23输入JSON；正式表只增加`reward03_questIndex.json`，不覆盖其他表或改奖池。
- `patrol-first-two/app.unity3d`使用2.2已评审包；20份同目录stq脚本替换为本轮中文合体包。
- `bundles/item`下13份原图奖励包；独立`story-reward-visual-fallback`下537份COMPAT图标及逐项manifest。
- `patrol-first-two/cch`下22份、`qbg`下25份；更新该覆盖层`manifest.json`，列全58条视觉映射与真实替补来源。
- 另外提高既有本地catalogue的`rootRevision`一次，作为缓存激活元数据；其原值由同步时读取，不能写死。现有巡检`active.json`入口继续复用。

默认运行同步工具仅逐字节校验ZIP，不改运行端。只有合并后显式执行以下命令才会同步；工具先fetch并比对`origin/main`中本轮编译／测试源码摘要，支持squash合并，未合并或主线内容不符时在任何备份／运行写入之前拒绝。

```powershell
python <extracted>/sync-story-combo.py <delivery.zip> --apply --runtime-root <existing-local-root> --active assets/pc/local-library-captured-r25-20261123/active.json --backup <new-private-backup> --repo <source-checkout>
```

工具只接受既有本地server和patrol覆盖层，不创建实例；先私有备份每个将被触碰的文件及rootRevision，写出`restore-list.json`，再按清单原子替换并读回摘要，失败则恢复已写文件。完成后仅重启既有本地stub并批次验收中文、自动、奖励弹窗和外观；本任务未执行`--apply`或服务重启。撤回时按私有恢复表恢复原后端／app／脚本／图标／视觉与修订号；既有11份原真图没有被打包覆盖。第2.4教程／成就及更多篇章不在本轮范围。

最终门禁：全量1499项，1430通过、69项按条件跳过，0 failures／0 errors（140.953秒）；新增13项合体测试均执行通过。contract_check为402端点／392调用边／111批次／0 issues，公开配置普通检查1266文件、实现暂存10文件及最终报告暂存2文件均0 findings；源JSON只读、47份生效模板前后摘要一致。

统一交付包`story-s22-s23-combo-delivery.zip`：**635个运行文件，18,107,370运行字节，637个ZIP条目，ZIP 16,169,961字节**，SHA-256 **`c5e130b462fa6062ac035fea5afb97b665b4ac354e0e1ab51ee74d0c96496ab9`**。全条目CRC及全部运行文件长度／SHA读回通过；余下2条目为部署manifest和独立同步入口。包的运行来源提交为`feba24236def5fbab878e3e6fd539d311530aaaf`；随后仅补充本报告／摘要记录的提交不改变运行文件，避免自引用哈希循环。合并后按包内635文件清单加1处动态rootRevision同步，本轮未执行。
