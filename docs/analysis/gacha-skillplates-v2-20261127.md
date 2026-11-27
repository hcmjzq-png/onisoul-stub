# 技能名牌 v2 定稿：501 包志莽行书与三色柔光

主人于待办 #34 选择候选2「钟齐志莽行书」及亮芯、细边、双层三色柔光。本轮完成 501 包离线重建；没有安装运行目录，没有执行客户端或数据库操作。子项为 S06.5 与 S12.2/3；原 PC 客户端待合并/获准安装后批次回归。

## 来源勘误与完整范围

主人已确认：`c7d5b6008517382d7895c17cfeb2152f`「连盾【壹】」也是早期 AI 兼容字图，**不是 2014 Capcom 真原包**。旧“唯一原包/永久保护”结论及门禁全部撤销；全库 **0 个真原版 skillplate**。此包已参与生成、载荷、安装及回退，与其他500包完全相同，不再例外保留。

501 = 494 个 G2/G4/G6 原表候选 + 6 个池外本地测试占位 + 1 个 AI 占位。每个输出 `source=compat_generated_calligraphy`、`install=true`；`originals=[]`、`original_skillplates=0`。严格前像来源：

| 前像来源 | 数量 | 处理 |
| --- | --- | --- |
| compat_generated_pr150 | 491 | 对照 PR #150 离线文件与原清单 SHA |
| legacy_local_test_placeholder | 9 | 逐包钉住已审计的「本地测试」包 SHA |
| legacy_ai_placeholder | 1 | c7d5b600，钉住早期 AI 包 SHA，允许替换和精确恢复 |

AI 前像 SHA256：`3c58c319c228ef200cccf68918841772ade2f8be2311c0196961ccb1d1d04f5c`。该 SHA 现在是严格前像门禁，绝非原画真实性或永久保护标记。历史 PR #150 清单里的3条 original_preserved 标签仅用于历史字节校验，不再被任何新构建用作原版证据。

## 审批配方与字体覆盖

主字体 `ZhiMangXing-Regular.ttf`，家族 **Zhi Mang Xing / Regular**，官方 Google Fonts 仓库 SIL OFL 1.1。构建必须显式传 `--font-dir`，文件必须匹配审批 SHA256 `644e0cae9b40f0b10ab729a01bd32032e3973bac22be3dccae01bf6ae7fde969`，并附外部 OFL 文本；来源URL、许可证URL与字体/许可证 SHA 存 manifest。字体不安装进系统、不提交Git，离线安装工具也不需要字体。

501 技能名共 **891 不同字符**，cmap非零字形 + 实际栅格非空/非.notdef 双重验证，主字体直接覆盖 **876/891**，缺15字：`‧ 俵 円 咲 巻 抜 毘 瀬 筺 薙 薫 鉾 髄 ｢ ｣`。按字形依次回退方正魏碑、楷体；只有标点可使用末级 Noto Serif SC：俵→魏碑，11个日文异体字→楷体，3个特殊标点→Noto。最终 **891/891、0缺字、0整行降级**。仅记录本机回退依赖，不分发专有字体。

S=256×64、L=512×128，分别独立以4倍目标分辨率绘制；S字身36px、后缀27px、括号26px，字距0.65px、最大文字宽204px，L按比例。约1px细暗边，无额外微加粗；内光 sigma1.15px/强度0.82，外光 sigma2.65px/强度0.42，从字形蒙版派生，不画任何底框。

| 三色 | 亮芯渐变 | 细暗边 | 内光 / 外光 |
| --- | --- | --- | --- |
| 冰蓝 | FFFFFF→E6F6FF | 0A1D3D | 38B6FF / 1464FF |
| 暖金 | FFFDE6→FFD966 | 201004 | FF9A1F / CC5800 |
| 玫红 | FFFFFF→FFE2EE | 2A0515 | FF3B92 / C4105A |

客观配色规则按优先级：rarity=3 或 category为etc/situation→玫红；其余 timing=round 或 rarity为2/100→暖金；其余→冰蓝。501项分布精确为 **rose220/gold254/ice27**。这是审批通过的兼容美术映射，不把 rarity=100 推断成原服稀有度排序，也不宣称恢复原服配色机制。

六个已审批样本（鬼焰剑舞、狮吼乃响、黑枪坚阵、太刀攻击【极】、姬将决河、尼御台【极】）的S渲染结果与离线 `brush-glow-samples/2-*.png` **逐RGBA字节相同**。全量包沿用同一公式，没有因打包或校验而改掉审批效果。当前预览 `preview-comparison.png` 为2260×2748，已把“连盾真原包参照”改成早期AI反例并展示新版连盾；所有缎带仍由真实图集像素提取。

## 只读校验与原子安装回退

独立验证501包/1002纹理：UnityWeb、Unity3.5/v9、PC7、小端、自包含、容器/预加载指针、RGBA32、无mipmap、Point、Clamp、原始底朝上RGBA与解码图一致；S/L尺寸正确，外圈安全区上下3px/左右12px（L加倍）alpha全部为0，非空、无裁切、居中、无填充底框。行书笔锋与柔光使alpha支撑范围可偏离排版中心最多2px，不能误作裁切；重叠光晕单独核查不透明笔画密度，避免把长拉丁名的柔光当矩形。

**P2-1已收口**：`verify(root, write_report=False)` 默认严格只读，不生成/更新交付内报告；CLI仅 `--report <explicit-path>` 落盘。仅传write_report=True而无显式路径也拒绝。构建阶段明确指定报告路径；安装只读审验。可用 `--asset-root` 对安装后目标与同一清单核验，不向目标写清单。

安装前全量检查501个现存前像，再只读核验全部载荷；任何缺失、错误SHA或路径越界均在写入/收据创建前拒绝。外部备份和收据持久化写入意图，同盘逐文件原子发布，普通异常自动恢复；进程中断可凭同一收据回退。回退预检全部当前文件与备份，拒绝覆盖后续编辑。原子性指逐文件发布，批次通过持久日志恢复，不宣称多文件整体原子。v3收据不再有原包保护字段；历史v1回退工具继续可用。

在指定离线目录的仅501资源文件临时夹实测：**install501→默认只读verify501→rollback501→c7错误前像全批拒写**；恢复后全部501文件SHA与初始完全一致。默认验证前后交付文件的SHA和mtime均未变化。夹内没有客户端、服务、MySQL或另一运行实例。

## 验证与复现

- 专项22项均通过：审批样本逐像素、876/891实际覆盖、三色优先级、c7可正常替换、默认只读、501安装/验证/回退/错误前像、备份/后续编辑保护、异常自动恢复、路径拒绝等。只对首次暴露的校验问题补跑相关失败项，没有重复已通过的无关验证。
- 现有gacha：32通过，2个历史v1资源opt-in跳过。contract_check：402端点/0问题；public-config全量与staged均0 findings；git diff --check通过。
- 二进制、字体、PNG、原表、完整清单和报告仅在离线交付目录；Git只包含工具、测试与文本验收。与PR#157文件交集为0，不改任何battle相关文件。

```powershell
python -m tools.build_skillplates_v2 --tables $env:ONI_TABLES --existing $env:ONI_EXISTING_SKILLPLATES --previous-delivery $env:ONI_GACHA_V1 --font-dir $env:ONI_BRUSH_FONT_DIR --out $env:ONI_SKILLPLATES_V2_DELIVERY
python -m tools.verify_skillplates_v2 $env:ONI_SKILLPLATES_V2_DELIVERY
python -m tools.verify_skillplates_v2 $env:ONI_SKILLPLATES_V2_DELIVERY --report $env:ONI_EXPLICIT_REPORT
python -m tools.manage_skillplates_v2 install --delivery $env:ONI_SKILLPLATES_V2_DELIVERY --target $env:ONI_PC_ASSET_ROOT --receipt $env:ONI_SKILLPLATES_V2_RECEIPT
python -m tools.verify_skillplates_v2 $env:ONI_SKILLPLATES_V2_DELIVERY --asset-root $env:ONI_PC_ASSET_ROOT
python -m tools.manage_skillplates_v2 rollback --receipt $env:ONI_SKILLPLATES_V2_RECEIPT
```

所有参数由操作者显式指定。构建输入只读，输出为仓库/输入之外的新空目录。本轮只有离线生成和文件夹演练，未触碰运行目录、MySQL、云端或原客户端；PR保持OPEN，不合并。下一步由协调者安排获准安装与原PC批次回归，无新增业务接口。
