# Item 58：19包 v3 卡面离线试点

基线为 main `e1227b6`；本轮仅开发工具、构建私盘staging与离线验证，未安装、未启动客户端、
未改既有运行目录、服务、数据库、代理或云端。原PC客户端待合并后批次回归。

## 交付与实测

工具与操作说明见 [card_facelift/README](../../tools/card_facelift/README.md)。
复用现有媒体包的UnityWeb容器和v9元数据补丁器；不更改业务API、角色表或发奖规则。

| 组别 | 包数 | 离线结果 |
| --- | ---: | --- |
| 五人v3 | 5 | 10张RGBA32大小图与Item57定稿像素完全一致，蓝底判据不命中，1024原画及其他既有对象字节一致 |
| 抢救原厂卡 | 11 | 按来源proof校验归档包SHA后整包原样复制；`_1_01/_1_02/_1_03/_3_01`四纹理尺寸、像素和原始对象SHA记录齐全 |
| 杂贺孙市G2/G3/G4 | 3 | 两张小图m_Name修正为对应阶位；正体粗白2/3/4仅改变数字框内像素，人物、雕花G与数字框外像素完全相同 |

合计19个UnityPy可解析包，产物共 **2,796,072字节**。每包的Container索引、preload切片、
PathID和双规格/原画导出均通过读回；38条assets/assets2请求经真正的StaticFiles解析命中
staging。该证据证明发布清单和路径可命中，不宣称运行服HTTP200或Unity实机加载通过。

一国姬源包仅有AssetBundle PathID1、1024原画PathID2。本轮新增小卡PathID3与预览PathID4，
新导出各有独立preload切片；原画PathID2原始对象体和类型树保留。其余四位主角无须改动索引，
仅替换两个小图对象。孙市原Container键已是对应阶位，但纹理m_Name仍是G1；只修小图m_Name，
原画/缩略图内部旧名随原始对象字节保留，原Container键继续提供正确的Load别名。

67套原生卡采样审计发现：**65套小图为DXT5（format12），2套为RGBA32（format4）**，
后两套为 `chara1_00839_01`、`chara1_01561_01`；全部为Point(0)、Wrap(1)、Aniso(1)、
MipBias0、no mipmap。包本身是 **UnityWeb format3 / serialized v9 / 3.5.6f4 / platform7**；
Unity4.3.7是客户端版本，不能代替包头版本。

PM已明确批准16张修改纹理统一RGBA32，保证定稿毛笔和5–6px阶位字零DXT5块状误差；
11个归档包不转码。新小卡补边、朝向、RGBA都按解码后逐像素检查；不以压缩误差冒充视觉无损。

模板由67套卡动态提取并在staging按输入SHA缓存；三张主人提供的JPEG背景入库。
没有Capcom提取图、字体或unity3d包入库。v3为保留已定稿半透明框缘RGB，仍从私盘v2成品
在原厂模板alpha内取色，v3成品只用于独立逐像素对照；这一依赖在工具README中明确列出。

## 验收边界与后续

staging中的 `manifest.json` 记录187个只读输入SHA、逐包/逐对象证明与67套采样审计；
`verification.json` 记录19包、10张v3、6张改阶、11个原厂归档包及38次路由解析全部通过。
`saika-grade-comparison.png` 展示三套原图/改图及小卡数字放大，已目检数字2/3/4可辨。
实际私盘路径在交付消息中给PM，不写入公开文档。

部署工具只作用于显式标记为local-test的既有实例；19包统一进入既有catalogue并合并active白名单，
保存20个目标的极简备份、独立rollback.py及一键rollback.cmd，递增rootRevision但保留tableRevision。
先核对staging基线与当前目标，再写入；失败恢复已写目标。回滚预检后续修改冲突，不覆盖后续工作。
本轮仅以临时合成文件测试部署和回滚，没有对运行服调用 `--apply-local`。
相关测试集：`test_card_facelift`、`test_perf_tier2_media`、`test_port_legacy_media`、
`test_local_library_overlay`，**59项及7个子用例通过**；PR workflow使用相同命令。

下一步：owner审绿合并后，由PM派部署人员执行README中的显式安装命令，重启既有本地stub/客户端，
读取新rootRevision、实际GET19包并进行720P卡库/预览批次验收。全库1,074/1,075数量口径仍沿用
Item57盘点差异，本轮没有批量处理或宣称全库完成，也没有新增接口闭环。
