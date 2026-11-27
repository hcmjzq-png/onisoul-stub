# S06.5 / S12.2/3 技能名牌v2定稿：501包

2026-11-27，主人待办#34选定2号志莽行书及三色柔光；501个包完成离线交付，未安装运行目录。全库0个真原版skillplate，c7d5b600是早期AI占位，原包保护门禁已撤销。

| 维度 | 本轮状态 |
| --- | --- |
| 范围与来源 | 494抽卡+6池外旧占位+1早期AI=501；全部compat_generated_calligraphy；前像491 PR150+9本地测试+1 AI |
| 定稿 | Zhi Mang Xing / Regular，4×超采样、36px字身、1px细边、双层柔光；rose220/gold254/ice27 |
| 字库与许可 | 官方OFL1.1，显式--font-dir；主字体876/891，逐字回退891/891，0整行降级，无字体入库 |
| 独立校验 | 501 Unity3.5 PC小端包/1002 RGBA32纹理，S/L尺寸、透明安全区、方向、Point/Clamp、无mipmap通过 |
| P2-1 | verify默认只读；仅显式--report路径写报告，默认核验交付SHA与mtime均不变 |
| 临时夹演练 | install501→verify501→rollback501→c7错误前像拒写；501前像精确恢复，无运行实例 |
| 测试 | 专项22通过；现有gacha32通过、2历史opt-in跳过；contract/public-config/diff通过 |
| 合并/部署/原PC验收 | 均未进行；PR#158保持OPEN；与PR#157零文件重叠；待协调者获准安装与批次回归 |

完整来源勘误、公式、SHA及复现见[本轮报告](../analysis/gacha-skillplates-v2-20261127.md)。旧“唯一真原包c7d5b600”和PR#150“保留3原包”均为错误来源标签，不再作为原版证据。
