# S06.5 / S12.2–3 抽卡修复包 C 验收

2026-11-27，基线 `5f9e5eb`。独立子项验收记录，保持与教学／战斗批次文件零交叉。

| 子项 | 当前交付 | 验收边界 |
| --- | --- | --- |
| S06.5 首张长演出 | 四后处理 Shader 保留原固定管线语义；所有合成目标 schema 使用 PC 标签/flags | 4 Shader、87 纹理、镜头/动画/Transform 对照通过；247 MonoBehaviour 独立扫描 0 非原生标签，114 ColorRGBA flags=0x200800；客户端待批次回归 |
| S06.5 组件及高稀有文字颜色 | GlowEffect/MotionBlur 仍启用；3911.glowTint 和 4007.rareColor_ 按原 PS3 float32 保留 | 独立解码原 PS3 字节，与候选自身 TypeTree 反读值逐分量精确相等；不依赖生产转换函数自洽回读 |
| S06.5 抽卡技能牌 | 494 原表候选齐全，3 旧占位按存在性跳过（当时误标原包）＋491 兼容生成；现由[501包定稿](gacha-skillplates-v2-20261127.md)统一替换；覆盖实际 36 URL/180 次 404 | 全包 UnityPy 反读、路径/对象名/像素校验通过；没有改技能状态或学习门槛 |
| S12.2 粒子颜色 | 魂签 83 ParticleSystem 共 214 packed RGBA 端序修正 | 对照原包只允许颜色四字节转换；没有改战斗转换器 |
| S12.3 离线安装与回退 | 统一 manifest、安装前 SHA 条件、原包保留、外部收据和备份、变更保护回退 | 往返／变更拒绝／已有新牌拒绝覆盖／缺 scene 明确 ValueError 测试通过；未执行实际安装 |

重建场景 SHA256：`339a71301a2433bb180fce0fd221899b4eca51d075219ffef89969fe8035c410`，
5,852,884 B；旧离线包保留在 history，494 个技能牌不变。专项 **19 tests / 0 failures / 0 errors**。

复评验证日志位于离线交付目录：`unittest-review-full.log`、`unittest-review-special.log`；
全量 **1808 tests / 81 skipped / 0 failures / 0 errors**，耗时 227.082 秒，
专项 **19 tests / 0 skipped / 0 failures / 0 errors**，显式启用真实离线目录的 494 包及场景全扫描均通过。
未设置显式离线目录环境变量时，两个真实媒体测试按设计 skipTest，纯逻辑测试不依赖本机盘符。
`contract_check`：402 端点 / 392 调用边 / 111 批次 / **0 issues**。
`check_public_config`（全部追踪文件及暂存内容）：**0 findings**；`git diff --check`：通过。

详情、构建、安装和一键回退命令见 [分析与交付说明](../analysis/fix-wave1-c-gacha-20261127.md)。
原版字体/技能牌外观待验证，本服生成字图明确标记 compat_generated；不存在新的业务字段分歧。
接入、合并、部署、客户端验收各自记录，本次没有写入运行目录、MySQL 或云端。
