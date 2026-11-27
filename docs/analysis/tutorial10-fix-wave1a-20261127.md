# 修复包 A：教学 10 格推进与续战（2026-11-27）

S03.2／S08.2／S12.3 验收增量。本批只新增独立构建器、测试和本记录，保持与并行战斗粒子、抽卡／技能牌补丁零文件交集；不修改系统总台账、运行目录、存档或云端，不提交资源二进制。代码与离线资源已准备；原 PC 客户端待合并后批次回归。

## 现象、根因和改动

旧 `build_native_story_qa.exploration` 是 4／5 格预览，使用 `quest_stepNext(0,0)`，只分派 eventType=6。原巡检构建器将这份脚本重命名为 `stq0_original_01`；现有 `stq0_main_01` 分派器的教学回退仍会调用它。第 10 格 eventType=7 没有续战、结算分支，也没有非零背景句柄触发的推进缩放／地形脚步声。

新增 `tools/build_tutorial10_delivery.py`，独立替换教学回退包，保持现有分派器、服务端状态机与并行文件不变：

- 探索完整处理 1–10 格，0 格播放开场，非零进度恢复探索；第 5 格战后继续第 6 格，不再退出预览。正常事件使用原表的精确脚本名。
- `quest_start` 后一次读取 `quest_getPunishScriptName`，优先把 `stq0_100010_99` 导向结算；小怪 `_05`／Boss `_98` 导向续战。兼容原生 Boss 恢复绕过 punish RPC、直接设置 lastEventId=7 的路径；显式同时识别 6／7。
- 恢复直接调用 `quest_transitionBattle`；原命令在 stepCount=0 时调用无演出的恢复请求，服务端 `executeQuestEx` 只重建已持久化的 pending 遭遇。XML 本身没有零句柄推进或额外恢复扣点。
- 每次真实点击先加载 `layer3 + quest_getNextBGImageName`，`waitLoad` 后调用 `quest_stepNext(exploreBG,nextBG)`，回收旧背景并交换句柄。非零路径使用原 `playTransitionEffect` 和 `playQuestButtonSE`；不重复叠加播放脚步。
- 第 10 格胜利后按顺序执行 `quest_processQuestResult`（原生调用 checkCompleteQuestEx）、胜利／结束对白、`quest_playItemGainResult`、返回选关。没有调用任务 12 领奖 API。
- 零点路径停止普通／完整自动，显示一次点数窗口，回到新的输入等待，不连续轮询／扣点。

协议／音效行为证据为既有 `QuestScriptCommand.cs` 的 startQuest、stepNext、transitionBattle、processQuestResult 和 playQuestButtonSE，以及 PR #139 的巡检生成流程。原表字段仍标 `bundle`；对白／站位沿用 S24 的 `author_completed` 本服补写，非找回原版 XML，实际镜头节奏与听感仍为待验证。

## 离线产物和清单规范

构建必须显式提供只读 assets、原画、全新输出目录和当前启用的 catalogue release；拒绝源／运行根／原画根重叠及覆盖已有输出。UnityPy／Pillow 是既有可选分析依赖，无依赖的默认单测可运行。

```powershell
python tools/build_tutorial10_delivery.py --assets <assets-root> --art <named-portrait-art-root> --out <new-offline-delivery> --release local-library-captured-r25-20261123
python tools/build_tutorial10_delivery.py --verify <offline-delivery>
$env:ONISOUL_TUTORIAL10_REVIEW = '<offline-delivery>'
python -m unittest tests.test_tutorial10_delivery -v
```

离线目录结构：`manifest.json`、`active-merge.json`、`xml/` 下 18 对可审阅 XML／JSON、`payload/local-library-captured-r25-20261123/` 下 11 个包，合计 **951,388 字节**。3 个脚本组包含教学主流程＋17 个既有对白入口／55 页；两个 after_loss 入口随包保留，未声称败退原演出已验。

| 相对包路径（位于上述 release 目录） | 内容 |
| --- | --- |
| `stq/5aa91c62ae09b6c926259b021a2e71e7.unity3d` | `stq0_original_01` 教学 10 格主流程 |
| `stq/7791537fac4c803514f42a1fb4edf408.unity3d` | `stq0_100010` 教学对白组 |
| `stq/6860e792eb792a8c23dafd94d81ad50e.unity3d` | `stq0_300001` 获将对白组 |
| `cch/820949fee1d6feb244de5ddce54b402e.unity3d` | 第 10 格 Boss 弓足轻同名原画无损重封 |
| `cch/d04bbf55323eb4174e387c0de02409e7.unity3d` | 茜同名原画无损重封 |
| `cch/560c9d81e29b3ff06851c134fab004b5.unity3d` | 信长同名原画无损重封 |
| `cch/fe4071fa9257f47c90b375c4df99345b.unity3d` | 复用豆吉现存包 |
| `cch/f4ce93ca57fd9ca98622d49ca59a92b4.unity3d` | 复用刀足轻现存包 |
| `qbg/9a24dc314a1999a6a50319f5b149957c.unity3d` | 复用教学背景 1 |
| `qbg/f9edb8a8fb3bc909934c94a581ff09ec.unity3d` | 复用教学背景 2 |
| `qbg/f4d6f02863f52ca249bfbfec8ce4bd63.unity3d` | 复用教学背景 3 |

教学主包 SHA256：`1af9a672726c6fc775817e3e67d795cdca06fe314ea1965b802fa52f4ed2bc92`。弓足轻包 SHA256：`60c9a27f2cf7fe8f5feff07c8c050210a03ebf109a64ac9ce8c443c43f53cc43`；完整 1024×1024 RGBA 像素 SHA256：`98685da4c19d1c1c0131caf4b0c4b6ce071cd6a78c2ad73bf5b50b384a044cba`，与 S24 原画证据一致，未缩放、裁剪或改色。

最终离线 manifest SHA256：`5b54c590f5c60566a7070c7775d4a3a56e0a7821b8af6f9a266f58071c3b9f4c`。清单 schema 为 `tutorial10-offline-delivery-v1`，每项记录 `file`、`install`、两种 `urls`、`bytes`、`sha256`、`previous_sha256`、`previous_published`、脚本前缀或像素证明；不记录私人绝对路径。`active-merge.json` 仅是本包 11 个白名单键到 SHA256 的映射，**不是可整份替换的 active.json**。

10 格原表均为 groundMaterial=1；原生 se100／se101／se102 映射 `footstep_01/02/03`，音频载荷分别 30,341／34,575／36,218 字节。清单记录其未修改的依赖 `bundles/se/8374ee1fba90f54f800a690c5dfa1976.unity3d` 及 SHA256 `edd976454a0b3363ca62465c4e28065f1b8eeb68c85260895e3d2505823531fb`；原包保留在本地资源根，不随本补丁重复替换。

校验器逐包检查 SHA256／大小、PC platform=7、全部 XML／字符串表原文、纹理像素、对白引用、跳转与 10 个事件分支；随后用真实 `StaticFiles.resolve` 离线核对 assets／assets2 共 22 条 URL，确保命中高优先级 catalogue 路径。音频依赖已在构建时按原表和载荷反读；这不等于实机已听到声音。

## 合并后同步到既有本地服的精确覆盖规则

本批未执行安装。owner 合并后，由协调端在既有本地服维护窗口按下面顺序同步；无需改 static.py、app.unity3d、数据库或存档：

1. 确认本地启用的 catalogue release 是 `local-library-captured-r25-20261123`，并先校验离线目录。若当前 release 已改变，使用新 release 重建本包；不要写入已不生效的旧目录。
2. 在运行目录外做私有差分备份：保存当前 `<assets-root>/<release>/active.json`、本清单 11 个 `install` 目标中已有的字节、每个白名单键是否存在／原值和旧 rootRevision。安装时再次比对实际目标与 manifest 的 previous 信息；发生并行更新先重新取快照，不覆盖其他补丁。
3. 将 `payload/` 的 11 个文件按原相对结构写入 **`<assets-root>/local-library-captured-r25-20261123/{stq,cch,qbg}/...`**。不要只放 bundles、patrol-first-two 或 presentation 底层目录；LibraryOverlay 在它们之前处理已发布的路径。
4. 读取**当下最新** active.json，将 active-merge.json 的 11 个键合并到 `bundles`（字典用键赋值；列表只追加缺失键）。保留其余所有键、tableRevision、baseScriptSha256 与 B／C 补丁；rootRevision 调高到大于当前值，不能回填构建时的旧值。文件全部就绪后原子替换 active.json，再重启既有本地 stub 并重启客户端以失效旧缓存。LibraryOverlay 的白名单在启动时加载，仅修改磁盘 active.json 不足以让已运行实例获取新键。
5. 在现有本地端验证教学主包／Boss URL 的实际响应 SHA256，并在现有角色上进入教学。预期 step=10/pending_battle 的旧遭遇直接续战，战后结算并返回选关；保留原遭遇、付费历史与任务 12 领奖收据。全新／途中角色验证每步推进缩放和脚步声。不得用重置进度或重领任务奖励替代修复验收。

撤回时仅恢复本次目标中原先存在的文件／白名单值，删除本次新增的文件／键；保留之后加入的无关白名单键，rootRevision 再提高。通过差分备份恢复，不整目录回滚并行 B／C 资产。无需变更任意玩家存档。

## 自动验证和实际边界

`tests/test_tutorial10_delivery.py` 的有界 XML 执行器运行生成主流程，实际走 build_registry 和内存事务存档 RPC；只模拟 Unity 渲染／等待协程，不能证明实机缩放时长、对白布局或音频听感。

- 真实执行 10 格，两个战斗使用生产战斗／结算链；战后继续第 6 格、最终 checkComplete 与奖励展示顺序正确。
- 逐格 1–10 重进；第 5 格和第 10 格 pending 均不推进／不扣点，其他进度平滑承接。
- 精确构造反馈状态 step=10／pending_battle／encounter=288139675／MP=40／任务12已领奖。任务12收据由内存完整任务链生成，再仅在测试内构造旧档不一致状态；未加载真实存档。两种原生恢复路径都回到同一遭遇，战后仅增加 Boss 和教学首通两条奖励收据，金钱增量与这两条收据相等，MP=40，任务12收据和状态保持不变；重试不重复发奖。
- 普通／完整自动及手动零点各等待新输入；旧双零句柄、缺 Boss 分支被拒绝；存在旧 patrol／base 包时 r25 仍优先；输出重叠／覆盖被拒绝。
- 可选实物测试仅从 `ONISOUL_TUTORIAL10_REVIEW` 读取目录；缺变量、目录或 UnityPy 时优雅 skip，不硬编码机器盘符。

验证结果：全量 `python -m unittest discover -s tests` 执行 1796 项，0 failures／0 errors，82 skipped，耗时 248.636 秒；其后新增覆盖层优先级和旧指令拒绝两个加固用例，最终教学专项 9 项全部通过且实物反读无 skip，最后补充的金钱收据断言也单独通过。按一次改动一次验证规则，不重复全量无关检查。`contract_check` 为 402 端点、0 issues；`check_public_config`／`--staged` 均 0 findings，`git diff --check` 通过。全量日志中的云端字样来自 fixture，临时 HTTP 监听来自既有单测，不是连接云端或运行端操作。

没有新增服务端响应字段／接口；当前能恢复回包的是既有 `quest/executeQuestEx`、`quest/getQuestBossPunish`、`battle/executeBattle` 和 `quest/checkCompleteQuestEx`，本次修复其客户端指令分派。下一个验收节点是合并后本地第 10 格续战至 checkCompleteQuestEx 的真实 PC 批次回归；新分歧为 S24 after_loss 入口尚缺可信原生触发，保持随包保留与待验证，不更改状态机。
