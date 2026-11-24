# 移籍冷却的本地闭环

2026-11-24，接入 `politic/mypage/migrate`、`getMigratePlansStatus`、`getMigratePlanCountryStatus` 及 `debug/clearLastMigrateTime`。限定既有本地测试端、普通小判方案；原城市、卡牌与历史保留，未复用建号赠送逻辑。冷却清理和撤回已由原 PC 正常查询及画面确认；普通移籍写入由真实 HTTP 验收驱动发起，未称为原生最终迁居确认按钮实测。

## 来源及范围

- **bundle**：原 `migrate_0001` 的 `credit=480`、`interval=2592000`、`upperRankAllowable=0`；原移籍页文案同样说明 480 小判及 30 天。
- **bundle**：`mypageEmigrateUpdate/mypageEmigrateObject` 消费 `migratableTime`、`migratePlans.<plan>.executable/reason`，理由包括 `canNotMigrateYet/lackOfCredit/openEvents`。
- **bundle**：选国响应为 `migratePlan/countries.<id>.migratable/rank/selfCountry.country/rank`，原简表只记录了回调内层的 country/rank；此处补齐层级分歧。成功移籍回调不读取业务负载，随后重载。
- **本地兼容语义**：同一事务只修改国家、已验证默认军师与颜色、小判及本次移籍时间；其他存档与引用保留。当前只允许普通支付 `migrateKey=0`，密钥／票券方式拒绝，非默认军师和无效颜色拒绝。
- **待验证**：原服移籍的国家排名准入和历史清理语义尚未恢复。选国 rank 使用明确的未知值占位 0，不宣称连接国力排名；只接入原表 upperRankAllowable=0 的这一项方案，暂按排除当前国家的本地白名单选国，其他方案拒绝。未宣称完整原服迁居流程或国家排名规则通过。

普通移籍保存独立回退收据。同一活动批次的同请求重试不再次扣小判、改时间；不同请求必须先恢复或保留本批。回退对实际差分进行冲突检查，恢复国家、军师、小判和原冷却；保留作废请求指纹，延迟重放已撤回请求拒绝。活动天下割据战期间按同一共享行锁拒绝移籍，避免报名国家变化。调试清冷却另用已有状态工具收据，先恢复清理，再恢复移籍，最后撤回测试小判。

## 实测

| 阶段 | 结果 |
| --- | --- |
| 正常移籍 HTTP | 验收驱动经现有会话补发测试小判后调用普通 `migrate`；国家 country30→country31，小判 480→0；重复相同请求后完整玩家及收据不变 |
| 入库与正常读取 | MySQL 保存移籍时间，正常状态 API 读到 `migratableTime=1798086771`，理由为冷却未到及小判不足；原 PC 重载主城背景变更，基本情报显示因幡伯耆（鸟取城），卡牌、建筑、编队均保留 |
| 初次客户端移籍页 | 12:39:15 正常 API 返回成功，客户端随后联机中断；当前已加载的预制件两个新增密钥按钮字段为空，原 PC 回调会无条件访问。属于客户端兼容问题，未把 HTTP 200 称为客户端成功 |
| 兼容包 | 只把对象 4532 的两个空按钮引用接到已有普通移籍按钮，供普通支付路径初始化；保留其余 5305 个对象载荷。不显示或实现密钥支付，服务端继续拒绝两种密钥模式 |
| 清理 | 12:57:23 真实调试 HTTP 清理；12:57:53 原 PC 正常查询 migratableTime=0，日期限制消失，仍显示真实的小判不足 |\n| 恢复冷却 | 按状态收据撤回；12:59:15 原 PC 再查询恢复 1798086771，画面重新显示 2026/12/24 12:32 前无法移居 |
| 恢复移籍及前置 | 桌面“恢复移籍前”按钮实际恢复国家30、默认军师和480小判，再撤回小判补发。完整存档只有 _revision 与 localMigrationUndoneV1 差异，武将19／装备0／建筑25，两个活动收据均结束；原PC基本情报重新显示纪伊（和歌山城）、武将19／建筑25 |

本机资源服务缓存为 600 秒。首次安装后客户端使用了安装前已缓存的 `mypageAssets`，不能把这个表现当成新包结果；12:56:23 原 PC 重新 GET 返回 200 后，12:57:08 移籍页正常显示日期限制及小判不足，无联机中断。原包 SHA `7997bc2e64bb18807d7792103f3daed1c9666397be64a4c1fb779618c1358734`，兼容包 SHA `0535f0280a601426191ab0d528eafcbaffa02c0ecd1eab8a9e486fea1604c2c7`。旧包及安装记录位于本机 `backups/migration-ui-20261124/`，恢复前核对当前摘要和旧包摘要。构建命令：

```powershell
python -m tools.repair_migration_buttons --source <已核对旧mypageAssets包> --output <独立新包>
```

服务器源文件另在 `backups/migration-20261124/` 备份。二进制包、完整存档、会话和收据不提交。

## 测试及分开统计

新增 7 项服务端回归通过：真实扣费与重试、清理与两层回退、鉴权及坏输入、活动行锁拒绝、保留后仍受冷却约束、撤回冲突、无冷却拒绝及客户端响应形态。另有 2 项实际兼容包回归通过，覆盖未知源拒绝、其他 5305 对象保留和重复修补拒绝；执行真实包测试时提供安装前备份。

```powershell
python -m unittest tests.test_local_migration -v
$env:ONI_MIGRATION_BUTTON_SOURCE = '<安装前mypageAssets备份>'
python -m unittest tests.test_migration_buttons -v
```

国政 `mightOfNation` 的 `scene/878a1c92a3e4729b0bc48bc26dfe5f13.unity3d` 12:33:30 五次 404 是独立资源问题；实际移籍入口为主城左上角等级区域 → 基本情报 → 第五页。没有把国政缺包归为移籍协议错误。后续国力流程若被该资源阻塞，将直接制作本地兼容包继续服务端验收。
