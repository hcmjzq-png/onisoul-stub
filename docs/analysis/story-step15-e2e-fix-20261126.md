# 第一章末格断线与领奖闭环修复

基线 `9d29264be7398fe7cce5a6965e1d2c91a29718f6`。本批仅源码、默认清单及离线内存回归；未写运行存档、未更新部署资源、未启停服务或客户端、未操作云端。客户端待合并部署后批次回归，不将离线战报可解算称为原PC播放已验。

## 四处修复

1. `server_tables.tsv` 在怪物表分类旁登记 `monsterMessage.json`，原资源根键 `message`，按文件名加载，避免其他消息表共用根键产生歧义。根因是清单缺项，文件本身已有。
2. 当前owned run末格 `pending` 的新 `executeQuestEx(expectedStep=15)` 同步自然回点后记录恢复收据，保持既有 `encounterId` 和step；不扣MP、不调用恶鬼发现、不新增遭遇、不添加付费步骤。时钟未推进的零MP仍为零；同run同操作仍深拷贝回放原收据，不再次同步。鉴权、可选runId、过期step及旧run operationId均校验。`getQuestEncount` 在pending时返回MVP待战，其余状态调用原handler；仅won/claimed抑制 `quest_1_0001` 第一章area1的旧story待战，其他19区与其他响应字段完整保留。`getQuestBossPunish` 仅won返回现有脚本，pending/claimed为none。
3. 满仓响应改为 `toInbox={"area": {itemId: float(count)}}`，无转投为 `{}`。内部发放收据仍保留物品平表；重复领奖reward三层及toInbox均为空，不重复发奖。
4. 现有巡检脚本顺序为 `quest_processQuestResult` → `quest_playItemGainResult` → `quest_transitionQuestSelect`。三者均是独立call语句；原绑定返回IEnumerator，脚本解释器耗尽当前协程才执行下一条，故会等待弹窗关闭及本地RewardProcessor处理后返回选关；再经正常主城入口回城，不改成自动回城。

## 客户端证据与字段来源

| 项目 | 来源 | 证据／分歧 |
| --- | --- | --- |
| 末格eventType=7.0 | bundle | 原 `quest_1_0001/1_1_15.event1` 为7；QuestScriptCommand:160-169的6/7同走onEventEnemy，:1487由7选择Category.Boss。巡检脚本只按末步与目标名分支，不依赖6；消除旧兼容type6的语义分歧 |
| pending的story投影与won的script | bundle | QuestScriptCommand:299-336的isBossRecover、startQuest先查待战，未恢复才查BossPunish；:1474的transitionBattle在stepCount=0时先stepNext重新取得遭遇。won无story且有script，使现有resume跳post |
| toInbox.area及数量 | bundle | QuestScriptCommand:993-1049按area/chapter/quest读取，与RewardProcessor按转投量扣除本地直发量一致 |
| 奖励窗口调用与等待 | bundle | QuestScriptCommand:234绑定IEnumerator；:1324-1382逐层展示，RewardMenu回调退出前yield；Script.Interpreter.evalFunctionCall耗尽IEnumerator |
| 15格／敌攻防智／本服操作收据 | 待验证（本服策略） | 不扩展到第二阶段，不声称完整原版随机事件、对白、战斗数值或整话奖励恢复 |

## 回归与部署后单步刷新

新增用例直接实例化生产 `TableCatalog`，保留三份默认清单，将原行夹具写成清单规定的JSON根键；走完整15步（含普通恶鬼发现）、零扣费末格恢复、包含monsterAction的真实胜利、首通两武将及5000金钱入库、重复领奖。夹具不会自行添加清单项，漏表会在真实resolve/load处失败。另核对恢复重登／零MP／同操作重试／新操作、旧run与旧operation拒绝、pending→won→claimed投影及满仓精确数量。

PR #126评审补充：覆盖MVP exploring/lost/won/claimed及其他非pending状态下全部19区旧待战（包含1_4第15格），分别验证旧位置是否与run记录相同；won/claimed只抑制本区旧待战。恢复用例分别验证零MP且未到回点时刻、自然回点后的HUD与收据重试；刷新脚本用例验证部分写入或替换失败时原包不变且临时文件清理。回落原handler沿用其既有存档规范化，测试夹具预先规范化上限、解锁及空巡检账本；不新增生产规范化规则。

既有本地表目录另做一次只读TableCatalog＋MemoryState闭环：15步、相同遭遇恢复、MP增量0、胜利含反击、两武将及5000金钱、重复领奖为空；实际加载14表：character、commonEffect、country_setting、item01、item01Message、monsterMessage、monster_story_1、playerLevel、quest_1_0001、quest_1_0001_reward、quest_1_index、raidBoss、raidBossEncount、raidBossLevel。条件装备依赖skill（4129行）、skillMessage（11760行）、tactics（595行）也通过真实目录读取；未再发现漏登记，全部业务写入仅在内存。

现有构建器新增 `--refresh-script` 定点入口，只重建并验证已存在的一份脚本包；先写同目录临时文件、关闭后以 `os.replace` 原子替换，异常清理临时文件并保留原包。不改app客户端、active标记、其他19份剧情或媒体。合并后在获授权的部署步骤、具备现有UnityPy构建依赖的解释器中运行：

```powershell
python tools/build_patrol_story.py --assets <asset-root> --refresh-script stq1_patrol0101_01
```

`<asset-root>` 为既有PC资源根，脚本读取仓库 `config/patrol-story.json` 及现有questCharacter/quest_1_0001表，用已安装目标包作模板，只替换 `patrol-first-two/stq/bc557cca0f285757eed315be4bf6a92d.unity3d`。未运行此刷新命令；当前包仍待授权部署时重建。

部署后仍须一次原PC现有pending存档续打：相同encounter、MP不再减少、胜利返回post、三项奖励弹窗、选关后正常回主城。战斗反击与overkill实际表现、原生图标可见效果仍待该批实测；不清档、不补写数据库。
