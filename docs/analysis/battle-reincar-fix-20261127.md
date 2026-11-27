# 战斗立绘常驻转生粒子：离线修复

本轮只修 `vsBattleAssets`（`56f27016`）的左右立绘子粒子；已形成可撤回离线包，未安装，客户端待合并后批次回归。未操作运行目录、MySQL、云端，未提交资源二进制；没有改抽卡相关文件。

## 根因与边界

来源为 PR #152 最终离线交付及既有考据快照，均只读。基线包实测 SHA256 为 `adab556ceb55cc01e8206ba77c9addfc0b7724771b0ce7ca30eed53a295ef2e2`。快照 `served-BattleLogManager.cs:475` 将 grade 范围限制为 1–10，`served-BattleFlowManager.cs:193`、237、242、264 递归激活立绘；仅改 `m_IsActive` 无法阻止播放。这是旧 PC 客户端对 PS3 后期对象图的兼容补丁，不是恢复原服转生规则。

修复将以下粒子的 `playOnAwake` 和 `EmissionModule.enabled` 均设为 `False`，保留 `looping=True`、颜色、曲线、材质、层级及所有引用。

| 子节点 | 左 ParticleSystem pid | 右 ParticleSystem pid |
| --- | ---: | ---: |
| Particleshock | 10293 | 10544 |
| Particlebackupperline | 10353 | 10522 |
| Particlewave | 10412 | 10498 |
| Particlefire | 10456 | 10457 |
| Particleupperline | 10497 | 10413 |
| Particlebackmist | 10521 | 10354 |

路径分别为 `btl_Chara_L_001/chara_L_001_A/Reincar_eff_L/` 和右侧对应路径。光环根 GameObject pid=2724／2299 原来已是 `m_IsActive=0`，本轮保持；根自身还有 ParticleSystem pid=10543／10294，原为非循环、关闭发射，也保持原字节。因此根下共有 7+7 个系统，实际修改严格为其中的 6+6 个循环子粒子。

独立 prefab `eff_Reincar_0001`（GameObject pid=2399）及其 28 对象子图完全保留。扫描全部 12,551 对象的 PPtr 后，子图之外仅 AssetBundle pid=1 的 preload／container 清单引用它，没有普通战斗组件引用；容器键实际为 `eff_reincar_0001`，不是普通战斗 `effect_99_*` 的别名。只读核对 Intro／Round／Friend／Flow 的既有 PC 反编译快照没有发现 reincar 调用，程序集的字符串也没有这个资源键。因此没有证据支持把它纳入本次普通战斗修复；不把清单可加载性写成战斗实际调用。运行时最终画面仍待客户端批次回归。

## 实现及独立校验

- `tools/battle_reincar_patch.py`：固定 PR #152 前像，校验两个原路径及 12 个目标；类型树编码后要求每对象恰有两字节由 1 变 0，直接覆盖原序列化文件的对象范围，保留整个元数据及填充。
- `tools/port_ps3_battle_scene.py`：只在普通战斗 `prefabs` 构建中接入同一目标约束，避免将来从 PS3 重建时回归；其他场景组不受影响。
- `tools/audit_battle_vfx.py`：原 PS3／PC 颜色审计只允许精确左右路径的两个开关同时关闭；其他粒子字段仍逐项比较。
- `tools/audit_battle_reincar.py`：不导入修复器、目标发现器、转换器或生产序列化函数。独立硬编码实测 pid／路径，重新读取对象和类型树，比较原始字节并反查 PPtr；颜色证据由固定摘要的 PR #152 原始独立报告提供。
- `tools/battle_reincar_delivery.py`：独立单文件白名单、原字节备份、绑定包摘要的审计报告、同目录暂存后 `os.replace` 安装／撤回，写前复核当前前像；不包含 BGM 写入动作。

独立扫描结果：

| 项目 | 结果 |
| --- | --- |
| 对象总数／所有 pid | 12,551，完全保留 |
| 变化对象／变化字节 | 12 个 ParticleSystem／24 个布尔字节 |
| 其余对象原始字节 | 12,539 个完全一致 |
| 其余 ParticleSystem | 348 个完全一致，包括两个光环根系统及独立转生 prefab |
| 元数据／非目标序列化字节 | 完全一致 |
| PC MonoBehaviour TypeTree 签名 | 全部 1,608 个完全一致，无禁用 PS3 标签 |
| pid=11779 | Vector3f 签名及 x=0,+350,0,-350,0… 原值保留 |
| ColorRGBA32 | 原 327 对象、770 个非对称翻正字段逐通道复核；其余原字段由逐对象字节及目标全字段复原比较保证 |
| RSX／未翻正颜色／悬空本地 PPtr | 0／0／0 |

独立审计还用真实包负例验证：恢复任意一个目标开关会报错，修改非目标根粒子 pid=10294 也会报错，不能靠生产修复函数自洽蒙混。

## 唯一最终交付

目录：`D:/onisoul-analysis/fix-battle-reincar-20261127/delivery-final/`。

| 唯一安装路径 | 新长度 | 新 SHA256 |
| --- | ---: | --- |
| `assets/pc/bundles/scene/56f270161dfd00d357c585cd7c9f4407.unity3d` | 345,179 | `3a8add60c06d2d32e4bdc32a1868aff5e0efbb38014fdf5f753e3d3b8cdfeaac` |

`previous/` 保存 PR #152 的 345,115 字节原包；安装要求当前文件长度及 SHA256 严格等于该前像，撤回要求当前文件严格等于本轮新包，后续漂移均拒写。`reincar-audit.json` 含每对象前后摘要、12 个精确路径／开关／字节偏移和独立 prefab 引用图；`original-vfx-audit.json` 保留摘要固定的原始颜色证据。交付内 `tools/` 的安装／校验工具仅需 Python 标准库，独立重新扫描另需既有 UnityPy。

本轮读取 PR #152 两首 BGM 校验其原摘要。临时目录 CLI 验收复制真实原 BGM 后，安装／撤回均核对全部文件摘要：mm_14=`41eeb09b…`、mm_15=`1bc99386…` 全程不变；交付不重复安装两首 OST。

```powershell
# 从 PR #152 离线交付重建，不读取运行目录。
python tools/battle_reincar_delivery.py build --baseline-delivery "<PR152-delivery>" --output "<new-offline-delivery>"
python "<offline-delivery>/tools/battle_reincar_delivery.py" verify --delivery "<offline-delivery>"

# 后续合并并由 owner 安排本地资源同步时使用；本轮仅在临时目录执行。
python "<offline-delivery>/tools/battle_reincar_delivery.py" install --delivery "<offline-delivery>" --target-root "<existing-local-root>"
python "<offline-delivery>/tools/battle_reincar_delivery.py" rollback --delivery "<offline-delivery>" --target-root "<existing-local-root>"

# 只读独立复核。
python "<offline-delivery>/tools/audit_battle_reincar.py" --baseline "<offline-delivery>/previous/assets/pc/bundles/scene/56f270161dfd00d357c585cd7c9f4407.unity3d" --candidate "<offline-delivery>/assets/pc/bundles/scene/56f270161dfd00d357c585cd7c9f4407.unity3d" --original-audit "<offline-delivery>/original-vfx-audit.json" --output "<new-audit.json>"
```

## 验证与剩余工作

- `tests.test_battle_vfx`：21 项中 19 通过，2 项原全量包测试因没有设置其所需全套源路径而跳过；没有回读运行目录补路径。
- 新增 `tests.test_battle_reincar`：13 项合成测试通过，1 项真实交付 CLI 端到端测试通过，1 项独立扫描负例测试（两个子例）通过。覆盖目标范围、只改两开关、坏前像、单文件白名单、备份／审计破坏、错误审计绑定、原子替换失败、暂存期间漂移、校验后载荷漂移和撤回拒写。
- 真实 CLI 端到端在本轮离线根下的临时目录运行，安装退出 0、撤回退出 0、坏前像安装退出 1 且零写入；真实两首 BGM 摘要不变。临时目录退出后已清理。
- `contract_check`：402 端点、392 边、111 批次，0 问题。`check_public_config` 全仓及暂存检查、`git diff --check` 通过，检查记录与单测日志均在本轮离线根目录。
- 专项状态记录在 [S12.3 验收补记](../project-status/battle-reincar-20261127.md)。资源尚未安装、客户端待批次回归，PR 保持未合并；下一个验收动作是合并后在既有本地客户端进入普通合战，核对普通武将和复用壳子的怪物不再常驻发射光环。
