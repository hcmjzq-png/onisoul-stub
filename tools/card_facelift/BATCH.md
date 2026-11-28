# Item 61：854 套离线批产

`batch.py` 没有安装、HTTP、服务重启或数据库入口。它读取已有资源并写独立 staging；
`batch_reports.py` 写审片和纯文本交付证据。本步骤仍需 PM 视觉审片和跨模型评审，
不代表已安装或原 PC 客户端验收。

## 输入与精确集合

私有 JSON 复用试点配置的 `assets/release/inventory/native_large_dir/crests/brush_bundle/fonts/digit_font`，
另加 `tables`（原表目录）、`names`（已核对姓名映射）、`effective_characters`（发布表扩展身份）。
示例路径使用 `<assets>`、`<evidence>` 等占位符，实际配置只放离线 staging，不入库。

读取底层 `bundles/chara` 与当前 `active.json` 发布覆盖，按实际导出和 alpha 解码锁定集合。
排除固定试点 19 包、10 个 dummy、220 个全透明原画及95个已完整包；强制断言剩余
313 个双缺与541个缺预览，合计854。每次续跑检查全部源包 SHA，禁止在输入漂移后混产。

541 张现有小卡检测维度、可见像素、颜色变化、主色比例及已知蓝底；有效者保留整个
Texture2D 原始对象字节，只增加 `_1_03`。检测是完整性筛查，原厂来源另外依赖既有包
和审片证据；不能把“非透明”直接改称已证实原厂。双缺或筛查坏图才重建两张。

P1 来自五个开放池 `lottery_oni/turf_war/green/yellow/black` 的正权重物品，经过
`item01.parameterId → character.images` 解析，加明确列出的常见名将优先策略。
P2 是其余目标。优先级是本批安装顺序策略，不改变服务端池、权重或角色映射。

## v3 复用与构图

直接调用试点 `compose`，沿用仓库三阵营画师背景、67套真卡提取的大小空框、阵营章、
金属角标、`eff3_100001` 飞白及逐字 YujiSyuku → MaShanZheng → 既有楷体补字链。
六字以内的原试点笔画、位置、描边和墨刷参数保持不变。更长名字压缩字距，收在G角标上方。

全部姓名在批产前通过 Unicode cmap 与非空栅格、notdef 比较；名字本身含 □／替代符直接拒绝。
本机已有三字体未覆盖的唯一标点 `‧` 使用 Windows 微软正黑体中导出的单 SFNT 补齐；
字体文件与提取工具依赖留本机、不提交，配置显式传入并记录 SHA。主体汉字仍逐字走原链。

有原厂小卡时优先用其人物区域的 SIFT/RANSAC 对应点恢复原构图，排除框、姓名和徽章；
需要至少6个内点、旋转项小于0.008及中位残差小于1原小卡像素。
不能匹配或原本双缺时，按最大可见透明连通轮廓、形态学去细武器后的上半身重心，
结合原1024画面中心的人脸常见区域约束肤色连通域，再作头肩特写裁切；
不允许最上方的手或金色武器直接成为头部。8张特殊姿态使用 `batch_anchors.json` 的
原画坐标网格人工量测锚点，并绑定原画RGBA SHA，来源变动即拒绝使用。
其余自动锚点是兼容构图启发式，不冒称量测人脸；
每包 manifest 记录方法、位置、脸部保护窗和无字脸重叠。人物源图顶部不直接一刀删除：
先剔除不相连的标题碎片，必要时移动渲染副本来避开试点固定上沿遮罩。

## 运行与续跑

```powershell
python -B -m tools.card_facelift.batch --config '<offline>/config.local.json' --staging-dir '<offline>' --scan-only
python -B -m tools.card_facelift.batch --config '<offline>/config.local.json' --staging-dir '<offline>' --workers 4
python -B -m tools.card_facelift.batch_reports --staging-dir '<offline>' --review-dir '<review>' --label-font '<font>' --public-dir tools/card_facelift/reports
```

首次 staging 可为空；已有输出必须有本工具的 marker。每包记录在写出、复读后原子落盘，
中断可运行同一命令，已完成包先验证再跳过。输入或配方代码 SHA 改变时拒绝混用旧记录。
失败项写 `failures.json`，其余成功项可续跑；`--limit` 的部分构建永远不标为完整交付。
纯验证入口 `--verify --staging-dir '<offline>'` 供交付后复核用，不必对已通过结果反复全量重跑。

生成纹理为 RGBA32，画布128×256／256×256，原厂可见窗120×160／180×240及透明补边。
每包保存后 UnityPy 复读导出、尺寸、采样、RGBA像素哈希，源1024对象字节和像素均必须相同；
不在允许变动集合中的对象逐一比字节。保留的小卡同样比原始对象字节。
manifest 包含真实源路径、逻辑名、UTF-16LE MD5请求文件名、源及产物SHA、大小、动作、桶和证明。
公开TSV将本机源目录替换为占位符，不提交客户端资源、字体、缓存和 `.unity3d`。

四张审片采用固定随机种子、三阵营／五池代表、长名及边界排序，可通过 selection JSON 定位样例。
未匹配的原厂卡及特殊姿态须结合报告额外抽检，自动格式与字节验证不能替代视觉审阅。

## 按桶发布与轻量回滚计划

报告阶段只写 `deployment-plan.json`、`active-before.json`、`active-merge-P1/P2.json`、
`rollback-P1/P2.json`。安装由获准的部署步骤执行：校验当时白名单与源／目标 SHA，备份小型
active 文件和实际将覆盖的目标包，再拷贝选定桶并原子合并白名单。
回滚按桶恢复旧条目和被覆盖文件，只删除此前不存在的目标；对照已安装 SHA 拒绝覆盖他人后续改动。
禁止整份旧 active.json 覆盖其他部署。无需复制整套客户端、库或数据库。

杯排查使用 `cup_sources.py --root '<readonly-root>' --index '<archive-index.json>' --report '<review>/cup-source-search.json'`。
它检查文件名、UTF-16LE MD5文件名、ZIP成员及已有纹理索引，报告搜索范围、错误和候选的像素哈希；
匿名截图无法靠文件名搜索穷尽识别，因此“尚无可核验原图”与“证明全机绝无原图”必须区分。
