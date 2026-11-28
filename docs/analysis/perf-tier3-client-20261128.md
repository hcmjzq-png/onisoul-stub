# Tier 3：PC 客户端离线性能补丁

基于合并 #176/#177/#178 的 `origin/main`（`879076316a78306770bfd4977f677759cb1d4e2c`），只交付构建代码、夹具与离线候选；未安装主包、启动游戏、重启既有服务、操作桌面或访问云端。客户端待评审合并后的本地批次回归，尚无 FPS、首帧或 BGM 首样本加速实测。

## 行为与证据边界

原版证据来自既有 PC 反编译源码与批准主包；以下参数属于本服兼容设计，不冒充原版规则。

| 项目 | 原版证据 | 本轮实现 |
| --- | --- | --- |
| 每帧回调 | `PC/CallbackQueue.cs:39` 按数量最多 10 次 | 维持数量上限并增加 3.5 ms 预算；运行中至少消费一个；回调可清空队列；空闲直接返回，正常稳态也不创建集合、闭包或扫描对象 |
| 内存复用 | `PC/AssetCache.cs:158` 零引用释放；`PC/AsyncLoadAsset.cs:83` 持有/释放原缓存引用 | 零引用 bundle 移交独立 LRU，最多 16 项、计费内存 64 MiB；只接受 `assets/`、`assets2/` 下 bgm/building/chara/cch，保留完整版本 URL；再次取得后立即移出 LRU，交回原引用计数 |
| 内存安全 | 原版 `Cache.clear` 使用 `Unload(false)` | 保留这一释放语义；不得 `Unload(true)` 或 Destroy 场景仍引用的资源。保留 bundle 和 LoadAll 对象强引用，避免 UnloadUnusedAssets 误收池中资源；成本含原生 Profiler、音频 samples×channels×4、RGBA/mip 上界和双倍余量。拒绝未知对象种类、超过预算或源包 >8 MiB；引擎 reserved memory 达 384 MiB 时清池、拒绝新保留。64 MiB 是保留池的保守计费上限，不是整个 Unity 进程内存承诺 |
| 缺包终止 | `PC/Loader.cs:248–269,330–344` 重试且错误分支不通知；`PC/AsyncLoadAsset.cs:49` null bundle 不继续 | 明确 HTTP 404 才负缓存 60 秒、最多 128 个键及有界顺序队列；完整 URL 含版本。原 assets2→HP 回退仍只试一次，两个来源均缺失后终止。有效订阅收到 null 终止结果，泛型上层也通知；异常订阅不阻断其他订阅；取消的订阅不通知 |
| 并发下载 | `PC/Loader.cs:203–229` 仅按 group/name 合并 | 原逻辑保留；process 增加跨组同完整 URL 的进行中下载合并，分别登记各组引用和取消状态。总并发仍 10；瞬态错误最多 5 次、0.2–1 秒有界退避、实际超时推进；HTTP 对象异常同样通知终止；cancelAll 显式清除订阅、表与 WWW，不依赖 Unity 对停止协程调用 Dispose |
| 只读 RPC | `PC/DeckScene.cs:178–259`、`PC/PlayerDeckCache.cs:89–125`；五个 getter 的唯一参数均为 token | 仅合并 getDecks/getDeckBonus/getProtectedCharacterIds/getProtectedEquipIds/getCharacterStoreInfo，且同 WebApiClient、同 token、同场景世代、两秒内且未完成；每项最多 32 订阅、最多 32 个登记项。每个回调取得独立 Hashtable/ArrayList 副本。不同 token、完成后重取、超窗均不合；任何其他 RPC 都打断合并窗口，原回调继续；场景 dropAllRequests/clear 则取消旧回调。写 RPC 不合并、不新增重试 |
| 主城 BGM | `PC/PoliticMap.cs:304–325` 任务就绪后检查入侵建筑和巨恶按钮状态 | 保留原顺序和选曲，不推测提前播放；通过近期 bundle/已解码对象复用减少返场加载。无证据表明可安全取消任务依赖 |
| 切场景 | `PC/StreamingSceneChanger.cs:118,185–201` UnloadUnusedAssets、按 BGM 分支同步加载、双 GC | 仅把 LoadLevel 选择条件导向已有 LoadLevelAsync 协程；保留原等待/回调、UnloadUnusedAssets 和音效处理。双 GC/Finalizers 改为单次内存压力 GC（reserved≥384 MiB 或托管≥64 MiB）；不改其他 BGM 条件 |

这里没有服务端字段或新 RPC 参数；不新增任何资源、余额、奖励等猜测数值。资源计费参数和毫秒目标仍需原 32 位客户端压力回归验证。BGM 曲目若解码计费超出 64 MiB，会沿用原释放流程，不保证每首都常驻。

## 叠加、保真和回滚

任务中的 `a02baa2d…` 是**已含 Wave4/Item25 的批准底片**，不是完全未打补丁的原版；不能重新施打一遍 Wave4。构建先校验底片 SHA 和两个 helper，再叠加当前仓库 Item52，最后叠加 Tier3。每层保留输入、输出与 manifest，两个 Wave4 helper 和对应调用者另经原 Mono JIT。

```powershell
python tools/build_perf_tier3.py build --app '<approved-a02baa2d-app>' --cecil '<cecil-net40>/Mono.Cecil.dll' --references '<shipped-managed-libraries>' --csc '<framework>/csc.exe' --mono '<client-root>/WebPlayer/mono/Stable3.x.x/mono-1-vc.dll' --output '<new-offline-output>'
python tools/build_perf_tier3.py verify --output '<offline-output>'
python tools/build_perf_tier3.py rollback --output '<offline-output>' --restored '<new-offline-restored-app>'
```

可选 `--item52-output '<verified-existing-item52-output>'` 复用已经通过 JIT/IL 的既有 Item52 层；仍校验其 manifest、底片和候选字节，不重跑无关层测试。所有输出须为运行目录外新路径，禁止覆写。回退只生成校验过的前像，不进行安装；合并后须另获本地同步任务。

离线交付：`D:/onisoul-analysis/perf-tier3-20261128/deliver/`，主包 SHA256 为 `e9d0c9329939bbdd7e7b3419d7c11389042a80e3b3b05e8bddb3a63a0fcaa615`（4,065,735 字节）。不提交游戏二进制。

- Item52 重建输出 SHA256 为 `1cb4a705b1347677913adc06550e5d3feca4b83d2d8f449fb07885b2182ccf1a`，与已交付候选逐字节一致；19 个原方法改动及新增 helper 完整继承。
- 性能层仅改变 16 个原方法；其余 26,850 个已有方法按规范化 IL 指纹逐个比较（指令、符号引用、局部变量、异常区间），全部相同。包括所有 Wave4、Item52 helper 和六个 OnGUI 包装；两层原方法改动集合交集为空。
- 根 manifest 含逐层变更方法及前后指纹；`tier3/manifest.json` 还列出每个保留方法的指纹。24 个非程序集条目均逐字节一致，并保存逐项 SHA256、UnityWeb format3/原版本/目录顺序及已知长度 LZMA 证明。
- 重新编译 helper、重新导入与重压缩后，完整 DLL 和 app 字节相同；不会把编译器随机 MVID 或时间戳带入候选。
- 新 import helper 修正了 mscorlib 嵌套泛型类型的 DeclaringType 映射；不改任何既有运行时方法。原 Mono 验证包含 Dictionary/List 枚举器及具体 `AsyncLoadAsset<GameObject>` 闭包。

## 验证记录与后续

机器可读摘要见 [同名 JSON](perf-tier3-client-20261128.json)。本轮 C# 夹具执行实际生产 helper，覆盖毫秒预算、40,000 稳态帧、LRU/上限/解码音频拒绝、版本键隔离、404/回退/异常终止、跨组单下载与独立取消、显式停止清理、五个 getter 合并及写入边界、参数隔离、回调数据隔离和场景取消。56 条断言在 CLR 和原 32 位 Mono 均通过；CLR 累计分配计数为 0，旧 Mono 的 GC.GetTotalMemory 无增量，后者单独不冒充累计分配计数。

候选通过 78 个性能方法 + 2 个具体泛型闭包方法的原 Mono JIT，Wave4 4 个目标和 Item52 50 个目标继续通过；全程序集 25,415 个有体方法解码，IL 0 失败。Item52 全部 9 项测试通过，包括两种 Start 顺序、F9、混合相机与零稳态扫描夹具。协议契约 402 端点/392 边/111 批次，0 问题；生产 TableCatalog 708/710，只有既有 `combo.json`、`strategy_battlefield.json` 缺口。

全量 unittest **2360 项，0 失败，124 项按既有外部资源/环境条件跳过**，433.673 秒；新增原 Mono 测试接线后的最终 Tier3 定向 3 项和 Item52 全部 9 项均为 0 失败/0 跳过。防泄露扫描结果写入 JSON。交付阶段只开 PR，PM 安排 DeepSeek 跨模型评审、owner 合并后另行热更；待实际本地客户端比较返场、缺包、编成、音频开关切场景和 32 位内存峰值。未将离线夹具或 JIT 等同原 Unity 场景验收；本轮未新增接口闭环或服务端协议分歧。
