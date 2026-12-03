# S12.3 领内巡检第 3～5 话离线演出包

30 章 / 300 页的 `author_completed` 脚本已离线编包并通过原 PC 托管解析器组件校验。演出、替补和门禁仍待原 PC 批次验收。本次未安装到测试服或云端。

## 原版资料和本服编排

| 话 | 台服原表设定 | 本服补写的演出氛围 |
| --- | --- | --- |
| 3 被遗忘的矿山 | 幻魔出现后，矿山发生异常锈蚀 | 锈色山路、旧矿具与矿灯 |
| 4 铁青色的街道 | 山贼出没，影响商路 | 断桥、驿站、仓库与归队 |
| 5 幻魔光辉之地 | 幻魔侵入领地外的荒野 | 异光、旧垒与归路烽火 |

- 台服原表的整话标题、设定、Boss ID 和 450 格背景键来自 [S31 原表证据](story-stage3-patrol-ch3-5-prep-20261127.md)。公开日文 PS3 记录另识别第五话标题「幻魔の栄える地」。后三话章名和逐页文本以 [S31 补写稿](../story-authoring/patrol-ep3-5-s31.md) 及[已核对输入](../../config/story-patrol-ch3-5-dialogue.json)为准。各章逐页表情、字幕节奏和背景原画仍待验证。[PS3 奖杯记录](https://himatrophy.com/trophy-matome/ps3/%E9%AC%BC%E6%AD%A6%E8%80%85-soul)
- Capcom 早期发布图 002/003 显示同一樱花林背景上左右并置人物，画框上下压暗，中央下方显示短句和「次」翻页提示。004/005 显示领内巡检的一话十章和篇章目录。试玩图 022 显示探索进度和岔路事件。截图仅下载至系统临时目录。逐帧节奏对照仓库前两话通看记录，后三话沿用补写稿自己的页面顺序。[4Gamer 发布图](https://www.4gamer.net/games/150/G015000/20120420040/) · [GAME Watch 试玩](https://game.watch.impress.co.jp/docs/news/531039.html) · [前两话通看记录](story-recovery-20261119/playback-notes.md)
- 原编剧确认蓑吉是在领内巡检修订时加入的随从，用于与领主对话。新稿用左右位和明暗切换呈现两人对话。公开图片中的村民、幻魔表情只能对应所拍场景，后三话逐页角色与表情仍无直接证据。[4Gamer 编剧访谈](https://www.4gamer.net/games/150/G015000/20130628015/) · [Fami通编剧访谈](https://www.famitsu.com/news/201306/28035660.html)
- 指定 Wikiru「鬼物語」页面未取到。仍可访问的 WikiWiki 记录止于前段。巴哈剧情帖索引可查到「竜虎激突編」讨论，与本批巡检后三话不同，正文页面返回 403。本轮也未找到可逐章核验的后三话录像。[Wikiru](https://oni-soul.wikiru.jp/) · [WikiWiki 巡检第一话](https://wikiwiki.jp/onimusyasoul/%E9%AC%BC%E7%89%A9%E8%AA%9E/%E9%A0%98%E5%86%85%E5%B7%A1%E6%A4%9C%E7%B7%A8/%E7%AC%AC%E4%B8%80%E8%A9%B1%E3%80%8C%E5%AD%A3%E7%AF%80%E5%A4%96%E3%82%8C%E3%81%AE%E6%A1%9C%E3%80%8D) · [巴哈剧情帖](https://forum.gamer.com.tw/C.php?bsn=22241&snA=1443)

## 编包和原 PC 解析

实际取得前两话 20 个 [试玩 B 组审阅包](story-playtest-b-fixes-20261126.md)。它们是基于 PC 格式的中文演出包，前两话原厂逐章脚本仍缺。30 章对应的 217 个原厂 stq 请求单独登记，本次离线目录中命中为 0。

逐一反读早期 20 包的 PC 平台 7 结构和双 TextAsset。新包复用容器模板布局，用补写内容完整替换两个文本对象。新脚本使用 `stq1_patrol{话}{章}_01` 和配套 `_stringtable.json`，外部包名按无末尾序号的逻辑名计算 UTF-16LE MD5。每章两页开场、两页途中、两页战前、两页战后、两页结语。开场在首格前，途中在第 8 格推进后，战前由终格 Boss 事件分派。战斗注释 30 条保留于输入，每章生成一个实际战斗入口。续接入口覆盖探索、待战、完成三种状态。

每包重复打包得相同字节，反读检查对象名、正文顺序、跳转和 `message.*.JP` 的 `@` 终止符。30 包合计 142,337 字节。原 PC `Assembly-CSharp.dll` 的 `Script.Interpreter.resetState`、表达式字典和 `Script.Messages.getMessage` 均离线执行，30 个入口和 300 页全部通过。检查发现旧编译器写作 `gt` 的表达式在该客户端注册为 `gl`，后三话用 `gl`。三种零点退出路径共检查 90 组。实际 GUI、Unity 原生资源加载、语音和战斗场景切换由后续批次核验。

## 引用与替补对账

本次审计使用原表导出、离线 PC 资源档案、前两话审阅包及旧备份。表中两种输入范围各自统计。此前 S31 的真实请求数为 1,213 包／7,572 对象，此次另核 1 个脚步包的 12 个对象。输出 `reference-audit.json` 共 1,214 包／7,584 个对象，含目标、状态、来源和替补候选。另有独立 `compat-map.json` 可供审阅和安装。

| 类别 | S31 历史缺口 | 本次离线档案读回 |
| --- | --- | --- |
| stq | 30 包、60 对象缺 | 30 包、60 个补写对象齐，原厂请求另外登记 |
| 背景 qbg | 58 缺包 | 61 缺包、6 个空或缺对象 |
| 人物 cch | 40 缺包 | 90 可读、41 缺包、6 个空或缺对象 |
| 配乐 bgm | 3 缺包 | 9 可读、3 缺包 |
| 图标 item | 5 首帧缺包，合计 5,955 个首帧／候选变体缺失 | 30 个对象可读、6,988 个对象随包缺失 |
| 战斗和登场语音 vse | 278 可读 | 88 可读、190 缺于离线档案 |
| 地形脚步 se | 承接前两话证据 | 12 个载荷可读 |

历史 6,056 个媒体缺口均有精确目标和来源对象，其中 513 个来源本次离线读回，5,543 个仅有 S31 来源证明。另有 87 个离线图标候选未找到替补，此组超出旧缺口范围，须按安装前资源重新核对。图标品级别名是闭包候选，实际客户端按哪些品级发请求仍待批次确认。两个 URL 命名空间均列入映射，成功下载后的 `LoadAsset` 仍须命中精确对象名。旧证据和新档案覆盖差异不用于推断运行服增加或丢失了资源。

配乐本次候选为 `mm_06_rhythm → mm_01`、`mm_08_pad_bell_mute → mm_08`、`mm_10 → mm_03`。其中离线命中的 `mm_08` 来自前两话的兼容演出包，实际音频沿用 `mm_02`。所有映射是 `COMPAT`，历史来源保留旧 SHA256，本次读回的来源另记载荷指纹。图标先找自身首帧，再找 S31 审阅的同类候选。对部分可用的目标包，安装器核对已有像素指纹和全部缺失对象名。

## 离线重现与原 PC 验收

构建在 Windows 用 Python、UnityPy、.NET Framework C# 编译器及离线 PC managed 依赖。清单里的 `input_1` 等按 `--bundles` 的传入顺序编号。脚本输出条件、目标文件哈希、输入稿及原 PC 程序集哈希见 `script-manifest.json`。

```powershell
python tools/build_story_ch35_bundles.py --templates '<ep12-review>/scripts' --assembly '<original-pc-managed>/Assembly-CSharp.dll' --managed '<pc-managed-references>' --output '<offline-package>'
python tools/audit_story_ch35_references.py --tables '<archived-pc-tables>' --bundles '<archived-pc-bundles>' --bundles '<ep12-review>' --package '<offline-package>'
python -m unittest tests.test_story_ch35_bundles -v
python tools/check_public_config.py --staged
```

离线安装入口支持将 30 个脚本与映射表原子放入新覆盖目录。若已取得可分发的 COMPAT 二进制，在安装命令加 `--compat '<prepared-compat-bundles>'`。工具按清单逐包验证，记录 SHA256 和回滚收据。当前交付含映射和安装工具，COMPAT 媒体二进制待装包阶段提供。回滚仅清理收据内的离线内容，发现人为改动立即退出。

```powershell
python tools/install_story_ch35_overlay.py install --package '<offline-package>' --target '<new-offline-overlay>'
python tools/install_story_ch35_overlay.py rollback --target '<new-offline-overlay>'
```

实机验收沿 [本地批次路径](story-stage31-patrol35-20261127.md#合并后本地实机验收路径本轮未执行)。先在实际安装目标复跑资源审计、确认各 COMPAT 对象并接通客户端门禁与脚本分派，再用同一前两话存档正常走 2-10 → 3-1、3-10 → 4-1、4-10 → 5-1。每话抽验画面／BGM／获将／发奖，重点看第 8 格途中演出、道路与 Boss 待战重登、战后续接和完成状态。未跑全量 pytest。
