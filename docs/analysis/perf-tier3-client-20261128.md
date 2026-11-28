# Tier 3：PC 客户端离线性能补丁

基于合并 #176/#177/#178 的 `origin/main`（`879076316a78306770bfd4977f677759cb1d4e2c`），只交付构建代码、夹具与离线候选；未安装主包、启动游戏、重启既有服务、操作桌面或访问云端。客户端待评审合并后的本地批次回归，尚无 FPS、首帧或 BGM 首样本加速实测。

## 行为与证据边界

原版证据来自既有 PC 反编译源码与批准主包；以下参数属于本服兼容设计，不冒充原版规则。

| 项目 | 原版证据 | 本轮实现 |
| --- | --- | --- |
| 每帧回调 | `PC/CallbackQueue.cs:39` 按数量最多 10 次 | 维持数量上限并增加 3.5 ms 预算；运行中至少消费一个；回调可清空队列；空闲直接返回，正常稳态也不创建集合、闭包或扫描对象 |
| 内存复用 | `PC/AssetCache.cs:158` 零引用释放；`PC/AsyncLoadAsset.cs:83` 持有/释放原缓存引用 | 零引用 bundle 移交独立 LRU，最多 16 项、保留预算 64 MiB；只接受 `assets/`、`assets2/` 下 bgm/building/chara/cch，保留完整版本 URL；`Take` 在返回前移出 LRU 并转交所有权，后续入池/淘汰不能影响已取得的 bundle |
| 内存安全 | 原版 `Cache.clear` 使用 `Unload(false)` | 释放路径不调用 LoadAll/Load/LoadAsync，不枚举或解码任何新资产；仅保留 bundle 本体，以已知 WireBytes×32、bundle 原生元数据×2 及每项最低预留（BGM 32 MiB，其余 16 MiB）中最大值计费。超出 64 MiB 立即拒绝；引擎 reserved memory 达 384 MiB 时清池、拒绝新保留。只用 Unload(false)，不 Destroy 或 Unload(true)。这是保守预留策略，不声称压缩字节能够精确计量所有已解码资源或整个进程内存 |
| 缺包终止 | `PC/Loader.cs:248–269,330–344` 重试且错误分支不通知；`PC/AsyncLoadAsset.cs:49` null bundle 不继续 | 明确 HTTP 404 才负缓存 60 秒、最多 128 个键及有界顺序队列；完整 URL 含版本。原 assets2→HP 回退仍只试一次，两个来源均缺失后终止。有效订阅收到 null 终止结果，泛型上层也通知；异常订阅不阻断其他订阅；取消的订阅不通知 |
| 并发下载 | `PC/Loader.cs:203–229` 仅按 group/name 合并 | 原逻辑保留；process 增加跨组同完整 URL 的进行中下载合并，分别登记各组引用和取消状态。总并发仍 10；瞬态错误最多 5 次、0.2–1 秒有界退避、实际超时推进；HTTP 对象异常同样通知终止；cancelAll 显式清除订阅、表与 WWW，不依赖 Unity 对停止协程调用 Dispose。固定 FieldInfo 槽只在注册时读取元数据，等待轮询使用新增 Loader.oniPerfRequestValid 直接读取原字段，消除反射键字符串和布尔装箱 |
| 只读 RPC | `PC/DeckScene.cs:178–259`、`PC/PlayerDeckCache.cs:89–125`；五个 getter 的唯一参数均为 token | 仅合并 getDecks/getDeckBonus/getProtectedCharacterIds/getProtectedEquipIds/getCharacterStoreInfo，且同 WebApiClient、同 token、同场景世代、两秒内且未完成；每项最多 32 订阅、最多 32 个登记项。每个回调取得独立 Hashtable/ArrayList 副本；分发每一个回调前复查场景代次与 Live，首个回调取消时立即停止剩余分发。不同 token、完成后重取、超窗均不合；任何其他 RPC 都打断合并窗口，原回调继续；场景 dropAllRequests/clear 则取消旧回调。写 RPC 不合并、不新增重试 |
| 主城 BGM | `PC/PoliticMap.cs:304–325` 任务就绪后检查入侵建筑和巨恶按钮状态 | 保留原顺序和选曲，不推测提前播放；通过近期 bundle/已解码对象复用减少返场加载。无证据表明可安全取消任务依赖 |
| 切场景 | `PC/StreamingSceneChanger.cs:118,185–201` UnloadUnusedAssets、按 BGM 分支同步加载、双 GC | 仅把 LoadLevel 选择条件导向已有 LoadLevelAsync 协程；保留原等待/回调、UnloadUnusedAssets 和音效处理。双 GC/Finalizers 改为单次内存压力 GC（reserved≥384 MiB 或托管≥64 MiB）；不改其他 BGM 条件 |

这里没有服务端字段或新 RPC 参数；不新增任何资源、余额、奖励等猜测数值。预留预算和毫秒目标仍需原 32 位客户端压力回归验证。预留计费超限的 BGM 会沿用原释放流程，不保证每首都常驻。

## 叠加、保真和回滚

任务中的 `a02baa2d…` 是**已含 Wave4/Item25 的批准底片**，不是完全未打补丁的原版；不能重新施打一遍 Wave4。构建先校验底片 SHA 和两个 helper，再叠加当前仓库 Item52，最后叠加 Tier3。每层保留输入、输出与 manifest，两个 Wave4 helper 和对应调用者另经原 Mono JIT。

```powershell
python tools/build_perf_tier3.py build --app '<approved-a02baa2d-app>' --cecil '<cecil-net40>/Mono.Cecil.dll' --references '<shipped-managed-libraries>' --csc '<framework>/csc.exe' --mono '<client-root>/WebPlayer/mono/Stable3.x.x/mono-1-vc.dll' --output '<new-offline-output>'
python tools/build_perf_tier3.py verify --output '<offline-output>'
python tools/build_perf_tier3.py rollback --output '<offline-output>' --restored '<new-offline-restored-app>'
```

可选 `--item52-output '<verified-existing-item52-output>'` 复用已经通过 JIT/IL 的既有 Item52 层；仍校验其 manifest、底片和候选字节，不重跑无关层测试。所有输出须为运行目录外新路径，禁止覆写。回退只生成校验过的前像，不进行安装；合并后须另获本地同步任务。

离线交付：`D:/onisoul-analysis/perf-tier3-20261128/deliver/`，评审修复版主包 SHA256 为 `cc01478d18dcfda5976146af876bbf13723d3acefb7e9a796baf6abf9a22d708`（4,066,073 字节）。不提交游戏二进制；前版交付整体保留在同级 `before-review-r1-deliver-cba863a/`。

- Item52 重建输出 SHA256 为 `1cb4a705b1347677913adc06550e5d3feca4b83d2d8f449fb07885b2182ccf1a`，与已交付候选逐字节一致；19 个原方法改动及新增 helper 完整继承。
- 性能层仅改变 16 个原方法；其余 26,850 个已有方法按规范化 IL 指纹逐个比较（指令、符号引用、局部变量、异常区间），全部相同。包括所有 Wave4、Item52 helper 和六个 OnGUI 包装；两层原方法改动集合交集为空。
- 16 个改写方法逐个验证预期指令序列、helper 入口和参数槽位；前缀插入路径还逐指令比较原生尾部，getCache 则复原插入的返回序列后比较。构建夹具分别破坏这 16 个方法，全部被校验拒绝。新增的唯一 Loader 字段读取桥也核对完整 9 条指令，并经原 Mono JIT；不新增或改写原字段。
- 根 manifest 含逐层变更方法及前后指纹；`tier3/manifest.json` 还列出每个保留方法的指纹。24 个非程序集条目均逐字节一致，并保存逐项 SHA256、UnityWeb format3/原版本/目录顺序及已知长度 LZMA 证明。
- 重新编译 helper、重新导入与重压缩后，完整 DLL 和 app 字节相同；不会把编译器随机 MVID 或时间戳带入候选。
- import helper 修正 mscorlib 嵌套泛型类型的 DeclaringType 映射；本轮另在重设模块前物化并重绑 InterfaceImpl/MethodImpl，避免新增闭包布局误读目标程序集的延迟元数据。此缺口曾被原 Mono TypeLoad 门禁拦截，修复后全绿；不改既有运行时方法。原 Mono 验证包含 Dictionary/List/Queue 枚举器及具体 `AsyncLoadAsset<GameObject>` 闭包。

## 验证记录与后续

机器可读摘要见 [同名 JSON](perf-tier3-client-20261128.json)。评审修复后的生产 helper 在 CLR 和原 32 位 Mono 均通过 68 条断言：原 40,000 稳态帧之外，新增进行中 leader/follower 下载等待 20,000 帧，CLR 累计分配计数为 0，旧 Mono 堆无增量；释放各路径 LoadAll 调用为 0，超预算/高压立即释放且无残留；Take 到 Acquire 间触发淘汰不卸载已取得对象；旧负缓存队列记录不会误删同 URL 的新记录；分发首个 RPC 回调中取消会阻止剩余回调。旧 Mono 的 GC.GetTotalMemory 不冒充累计分配计数；Loader 私有字段桥在夹具中用相同直接字段读取替身，实际注入版本另经完整 IL 断言与原 Mono JIT。

修复版候选通过 79 个性能方法 + 2 个具体泛型闭包方法的原 Mono JIT，Wave4 4 个目标通过，Item52 原 50 个目标证明随未改动的层保留；全程序集 25,416 个有体方法解码，IL 0 失败。Tier3 3 项加 Item52 全部 9 项共 12 项定向测试，0 失败/0 跳过，包含两种 Start 顺序、F9、混合相机与零稳态扫描夹具。前版协议契约 402 端点/392 边/111 批次零问题和生产 TableCatalog 708/710 的记录保留，本轮未涉及服务端协议或表，不重复检查。

前版全量 unittest **2360 项，0 失败，124 项按既有外部资源/环境条件跳过**，433.673 秒；按本次定向任务要求未重跑全量。防泄露扫描及本轮定向结果写入 JSON。修复对应 P1-1、P2-1/2/3，并同时处理 P3-1/4；仍由 PM 安排 DeepSeek 增量复审、owner 合并后另行热更。待实际本地客户端比较返场、缺包、编成、音频开关切场景和 32 位内存峰值，未将离线夹具或 JIT 等同原 Unity 场景验收；本轮未新增接口闭环或服务端协议分歧。
