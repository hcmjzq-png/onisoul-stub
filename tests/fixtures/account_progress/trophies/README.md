# 普通等级成就样本

2026-11-25 将原首两档奖励样本扩展为 `playerLevel_001..017` 的完整确定奖励槽位；仅保留实际使用的非空槽位字段。`ordinary-trophy-items.json` 提供这些奖励的原物品分类、最小实例／药品／图纸引用、魂上限及 1..20 级等级引用，不包含角色存档或连接配置。

源为既有本地原 PC 导出的 `reward06_trophy`、`mypage_trophy`、`trophy_setting`、`item01/04/07/08`、`character/potion/draft/defines/playerLevel`。原 `reward06_trophy.json` 文件 SHA256：`68cf7b61a39ee535d3eea0d72962f6e9d310ce22d4987e409e751839276a1def`。17 档门槛为等级 4..20，19 个奖品 ID；所有非空槽位均为独立组、100% 且固定数量。

旧研究报告的首两档样本哈希描述当时状态，不作为当前扩展样本的哈希。当前测试同时核对首档、末档、全部档位奖励总量以及实际实例／物品库存，不以占位奖励替代原表。
