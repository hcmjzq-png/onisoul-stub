# P1-A：六组 PS3 原版建筑无损离线抢救

2026-11-27。文件组补齐至 **289/289**；同名 GameObject 容器实际命中
**2302/2696**，不宣称 2696 个模型全部可加载。6 组新增包对应 1021 行原表，
其中 **1015/1021** 命中直接容器；另 6 行是原盘固有缺口，均未被
`building.json.waitImages` 引用。本批没有补造模型、添加猜测别名或改写原表。

## 口径纠偏与完整证据

外部考据质检报告 `ps3-pc-asset-audit-20261127.md`（非本仓库内文件）以 `buildingModel.fileGroup`
对应包存在，推算 1675 + 1021 = 2696。这是文件组覆盖，不能证明每行同名资产存在。
本批逐行核对 AssetBundle 容器实际指向的对象类型与 GameObject 名称，发现：

| 范围 | 文件组 | 原表行 | 同名 GameObject 直接容器 | 缺口 |
| --- | ---: | ---: | ---: | ---: |
| 既有离线 PC 基线 | 283 | 1675 | 1287 | 388 |
| 本批原盘抢救 | 6 | 1021 | 1015 | 6 |
| 合计 | 289 | 2696 | 2302 | 394 |

协调者已明确批准以上真实基数及全部缺口透明交付，撤销原先“1021/1021 容器命中、
2696/2696 模型可加载”的错误验收前提。完整 **394 行**见
[表与容器分歧 TSV](p1a-buildings-full-20261127-gaps.tsv)，同时完整保存在离线
`manifest.json.table_container_gaps`，包括同名对象 PathID 和实际 waitImages 引用标记。
匹配到嵌套同名 GameObject 也不冒充可通过 AssetBundle 直接加载的模型。

新增源缺口的原盘证据如下；PathID 在转换前后保持不变：

| 原组 | 原表模型 ID | 原包同名 GameObject PathID | waitImages 引用 |
| --- | --- | --- | --- |
| building00004 | building090_003_01_01_1_1 | 无 | 无 |
| building00004 | building090_003_02_01_1_1 | 无 | 无 |
| building00004 | building090_003_03_01_1_1 | 1340,1387,1411,1523,1727,1977,2090 | 无 |
| building00005 | building030_007_01_01_1_1 | 无 | 无 |
| building00005 | building030_015_01_01_1_1 | 988,1120,1386,1399,1510,1579,1631 | 无 |
| building00005 | building030_020_01_01_1_1 | 1071,1087,1204,1277,1375,1378,1429,1437,1530,1613 | 无 |

## 转换范围与格式

先只读检查既有 `port_building_bundle.py`：旧工具只支持对象 ID 完全匹配的单样本，
不能直接转换本批两个大型包。本批新增独立批量工具，复用旧工具已核实的静态网格转换、
可靠大端 TypeTree 读取和既有 v9 序列化基础；没有修改任何既有文件。

只读完整备份包含 282 个 building 包及 1 个 product00001 包，覆盖 283 组。
审计报告将其中 278 个 building 包标为迁移、4 个标为原 PC。
实测 283 组共享同一套 12 类原生 PC TypeTree：277 张 RGBA32、6 张 DXT5。
本批以该基线最小完整包作 PC 元数据模板，记录模板和两张原表的 SHA256。
基线包、表和 PS3 源包在独立验证时再次按摘要核对，全程只读。

| 新增组 | 原表行 | 直接容器 | Mesh 对象 | 全部对象 | PC 包字节数 |
| --- | ---: | ---: | ---: | ---: | ---: |
| building00004 | 528 | 525 | 529 | 5302 | 318805 |
| building00005 | 437 | 434 | 443 | 4452 | 365206 |
| building00232 | 34 | 34 | 33 | 511 | 107246 |
| building00000 | 8 | 8 | 8 | 84 | 69149 |
| building00061 | 7 | 7 | 7 | 74 | 19068 |
| building00282 | 7 | 7 | 11 | 108 | 56476 |
| 合计 | 1021 | 1015 | 1031 | 10531 | 935950 |

`building00282` 原包即包含 4 款归属 `building00003` 的
`building200_036/037/038/042` GameObject 模型，本批保真保留这些原始对象，
因此该组 7 行原表对应 11 个 Mesh。

全部标注 `source=repacked_original_ps3`，不是找回原版 PC 包。
逐包完整源/输出 SHA256 见 [包摘要 TSV](p1a-buildings-full-20261127-packages.tsv)。
输出为 UnityWeb v3 / Unity 3.5.6f4 / serialized v9 / platform=7 / 小端，
文件名严格按 `md5(logical.encode('utf-16le')) + '.unity3d'`，内部归档名由内容摘要生成。

- 保留所有原始对象 ID、GameObject、材质、动画、容器/preload、原始点击遮罩和引用。
  TextAsset 点击遮罩本来就是字节载荷，不整块翻转；PS3 Mesh 尾部 8 个零字节不写入 PC。
- Mesh 沿用已核实的静态未压缩布局：channelMask=43、stride=48，stream.align=16 是元数据。
  索引逐 16 位换序，12 个 float 顶点分量逐 32 位换序；独立校验器比较每个数值，
  并检查有限浮点、索引范围和 submesh 范围。未知压缩、蒙皮、流布局显式失败。
- 6 张原盘纹理均为 DXT5，保留原始压缩字节、尺寸、MipMap 和采样设置；Pillow 与 UnityPy
  独立解码核对像素和翻转方向，源与输出像素逐字节相同。没有转 RGBA32 膨胀。
  通用校验及黄金像素单测另覆盖 RGB565 的 PS3 大端 16 位换序和 RGBA32 字节通道。
- 6 组没有内嵌 Shader，也没有 MonoBehaviour 或 ColorRGBA32。
  所有材质/内置引用仅指向 `library/unity default resources` 的原生 ID 30、34，
  外部 GUID 逐 32 位换序；不注入替代 Shader。全包扫描 **0 RSX / 0 非原生 MonoBehaviour 标签 /
  0 未翻正打包色**；12 类对象白名单显式拒绝任何白名单外类别（含 MonoBehaviour/粒子），
  并显式拒绝任何 `ColorRGBA32` 字段；本次 6 包源内这些对象及字段本就为 0。
- 对每个源对象使用原 PC TypeTree 输出，再由独立校验器与 PS3 源字段逐项比较。
  每个直接模型记录根 PathID、可达 Mesh、对象图大小及对象图 SHA256；缺口单独记录。

## 离线交付和撤回

离线交付目录名：`p1a-buildings-full-20261127`，不入 git。目录包含 `bundles/` 六包、
`reports/` 六份逐模型/逐包证明、`baseline-report.json` 全 283 组/1675 行基线、
`manifest.json` 全部摘要及 394 项缺口、独立安装脚本和本地检查日志。
不复制客户端、不启动联调实例、不连接 MySQL，也未部署/修改本地运行目录或云端。

本批 manifest SHA256：
`c88636eb4dacdb311f430544e0dabd9581d52620ac7b82adf0ff5010d5d15b7a`。
安装脚本仅依赖标准库，先校验用户提供的已审阅 manifest 摘要及全部包/报告摘要。
只允许新增六个目标，不覆盖或收编同名现有文件；兄弟暂存目录上的硬链接保留所有权凭据。
任一步失败只撤销本次成功链接的文件；回退先全量预检摘要及同文件身份，再移除自身文件。
遇到修改或替换拒绝回退并保留现场；准备态日志支持中断后恢复。日志和暂存字节保留作证。

以下变量须由操作者显式填写，工具和测试均无个人路径默认值：

```powershell
python tools/port_ps3_buildings_full.py --source-dir "$env:ONISOUL_P1A_PS3_BUILDINGS" --pc-root "$env:ONISOUL_P1A_PC_ROOT" --out "$env:ONISOUL_P1A_OUTPUT"
python tools/verify_ps3_buildings_full.py --verify "$env:ONISOUL_P1A_DELIVERY" --pc-root "$env:ONISOUL_P1A_PC_ROOT" --source-dir "$env:ONISOUL_P1A_PS3_BUILDINGS"
python tools/manage_ps3_buildings_full.py verify --delivery "$env:ONISOUL_P1A_DELIVERY" --manifest-sha256 c88636eb4dacdb311f430544e0dabd9581d52620ac7b82adf0ff5010d5d15b7a
python tools/manage_ps3_buildings_full.py install --delivery "$env:ONISOUL_P1A_DELIVERY" --manifest-sha256 c88636eb4dacdb311f430544e0dabd9581d52620ac7b82adf0ff5010d5d15b7a --target-buildings "$env:ONISOUL_P1A_INSTALL_BUILDINGS" --journal "$env:ONISOUL_P1A_INSTALL_JOURNAL"
python tools/manage_ps3_buildings_full.py rollback --journal "$env:ONISOUL_P1A_INSTALL_JOURNAL"
```

真实目录专项测试通过 `ONISOUL_P1A_PC_ROOT`、`ONISOUL_P1A_PS3_BUILDINGS`、
`ONISOUL_P1A_DELIVERY` 启用，任一未配置或目录缺失即 `SkipTest`。
正常城下町显示、点击、建造及重登均为 **客户端待批次回归**，未声称原引擎验收。

## 检查记录

- 专项单测：**17 项通过，0 failures / 0 errors**，包括顶点损坏拦截、纹理黄金像素、
  真实源/输出摘要和缺口、安装竞争、部分中断恢复、拒绝覆盖及所有权丢失回退。
- 独立离线 `--verify`：六包源/输出逐对象、全纹理像素、283 组基线和全部 394 项分歧通过。
- `contract_check`：402 端点，0 问题；`check_public_config`：0 findings。
- 全量 `python -m unittest discover -s tests`：**1804 项，0 failures / 0 errors**，
  **82 项按环境跳过**，266.949 秒；其中真实目录专项未配置环境时优雅跳过。
- `check_public_config --staged`：8 个新增文件，0 findings；`git diff --check` 和
  `git diff --cached --check` 均无问题。与核对时 25 个开放 PR 的文件交集为 **0**。

只新增本任务独立工具、单测和报告；PR #150/#151/#152、P0 工具、业务/静态路由均无文件修改。
