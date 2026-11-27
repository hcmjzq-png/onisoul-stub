# Item #51：PR #175 本地测试服热更

2026-11-28，main `e9466c977da829cb47bcfef6ecb2520dee13d9d3` 已安装既有本地测试服。**rootRevision=37，tableRevision=25**；客户端待批次回归，云端未部署。

相对上次运行的 `433d730`，应用目录只有 `app/business/quest_battle_formation.py` 一处变化。运行目录已对齐新 main，跟踪文件干净；编队文件与新 main 的 Windows 检出文件逐字节一致。其余变化为 PR #175 的工具、测试及文档，没有其他后端变更。

只替换两枚新版 empty_root 战斗包；用当前 main 工具重建后，与 PR #175 审阅产物逐字节一致。

| bundles 相对路径 | 字节数 | SHA256 |
| --- | ---: | --- |
| `giganticBack/bf73136252cddb77ce36254babe71955.unity3d` | 87780 | `f8366e87745438b5b43eb34327db1076940d455cb213b76fc835fe451acab8dc` |
| `giganticBack/341c53b47ac6e0eceb33fb8ccb1c1d2d.unity3d` | 78725 | `d951df1e1eeb83dd9b9fce474baa10bf8e85ebc56b3ad5151d0e2e8dd9235e90` |

通过原有 `80 → 18082 → 18081` HTTP 链路，两包均返回200且长度／SHA256与安装产物相同。UnityPy 对 HTTP 字节回读确认：各5对象（AssetBundle、GameObject、Transform、两枚Texture2D），0渲染对象；001名牌bbox `[19,5,493,123]`，002为 `[94,5,417,123]`，均位于左上512×128；`x≥512`、`y≥128`的Alpha及RGBA全部为0。r25清单不遮蔽两包。

九项定向测试通过、0失败／错误／跳过，覆盖耗尽战术的巨恶实际解析、扣减／重放、防伪、共享编队及名牌槽位边界。未重跑已通过的Wave5整轮回归。

主人存档用 `START TRANSACTION READ ONLY` 读取，随后ROLLBACK并关闭连接，再在禁止数据库连接／保存的进程内调用已安装的 `GiganticRaids.formation()`。读取时目标战术库存确为0，但当前保存编队已无该战术引用，因此仅在内存副本的quest.0首个有效槽补上该引用：成功组装5名武将／5张战报卡，目标位置战术为空，函数输入及原存档快照均不变。没有执行战斗或写库。

Stub PID **37624**；Portal保留 PID **39104**，`/admin/gigantic` HTTP200。健康检查及版本接口经本地链路通过；启动未使用 `--init-schema`。

轻量目录 `wave5-pr175-hotfix-20261128`：仅3个文件前像（旧编队文件与两包），合计 **1,191,499字节**；加回滚清单共 **1,196,555字节（1.141 MiB）**。回滚清单记录旧main、文件SHA256、缓存版本、overlay条目和build_id；未做数据库或全量资源备份。

保留全部既有菜单合图、GO63场景、三枚道具图标、两首OST BGM及Wave4主包，物理文件和实际HTTP主包哈希均未改变。未触碰云端或桌面GUI。下一步由主人从原本地入口重开，确认001/002固定名字、正常开战及战后返回。
