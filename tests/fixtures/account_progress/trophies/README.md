# 普通等级成就样本

2026-11-25 将原首两档奖励样本扩展为 `playerLevel_001..017` 的完整确定奖励槽位；仅保留实际使用的非空槽位字段。`ordinary-trophy-items.json` 提供这些奖励的原物品分类、最小实例／药品／图纸引用、魂上限及 1..20 级等级引用，不包含角色存档或连接配置。

源为既有本地原 PC 导出的 `reward06_trophy`、`mypage_trophy`、`trophy_setting`、`item01/04/07/08`、`character/potion/draft/defines/playerLevel`。原 `reward06_trophy.json` 文件 SHA256：`68cf7b61a39ee535d3eea0d72962f6e9d310ce22d4987e409e751839276a1def`。17 档门槛为等级 4..20，19 个奖品 ID；所有非空槽位均为独立组、100% 且固定数量。

旧研究报告的首两档样本哈希描述当时状态，不作为当前扩展样本的哈希。当前测试同时核对首档、末档、全部档位奖励总量以及实际实例／物品库存，不以占位奖励替代原表。

后续整体批次新增 `cumulative-trophies.json`（旅交易6、恶鬼击破6、合战胜场6、鬼签7，共25档），以及 `point-trophies.json`（恶鬼35、普通合战10，共45档）。均为同一原奖励表及本地已恢复原物品表的最小消费字段投影；后者只保留country01所需的所属国映射，不含私有账号、进度或连接配置。独立组权重1与100均存在；专属目标group=none表示独立槽，不能当成空奖励。未包含没有正常玩法计数的71档，完整范围见[成就整体](../../../../docs/analysis/achievement-systems-20261125.md)。
