# 本地收件箱发包工具

在现有本地测试服的服务端目录运行，用其 Python 环境执行 `tools/issue_parcel.py`。工具读取既有本地环境配置，通过本机文件与数据库权限操作。

```powershell
python tools/issue_parcel.py --list-rewards
python tools/issue_parcel.py --player "角色名" --item gold=100 --item exp=10 --item potion0000101=1
python tools/issue_parcel.py --player "角色名" --item gold=100 --item exp=10 --item potion0000101=1 --send --issuance-id tutorial-001 --reason "收件箱验收"
```

`--player` 精确匹配角色名。也可用 `--player-id` 选择角色。每个 `--item` 都加入同一个包裹。资源别名为 `gold`、`wood`、`food`、`iron`，经验值别名为 `exp`。消耗品用 `--list-rewards` 列出的 `alias` 或 `itemId`。目录中的 `hasIcon` 表示本地是否有对应图标文件。默认预览收件人和奖励。提交用 `--send` 和发行编号，重试保留同一编号与内容。发行编号按角色记录。资源容量不足时整包留在收件箱。

## 协议依据

| 字段或行为 | 来源 |
| --- | --- |
| `inbox/getParcels` 的 `parcels`、`totalCount`、`createdTime` 和 `rewards` | `bundle`，`InboxReader.cs:85–159` |
| `inbox/resolveParcels` 的 `successful`、`successful.<id>.rewards` 和 `failed` | `bundle`，`InboxResolveWorker.cs:10–32` |
| 金木粮铁、经验值和消耗品 | `bundle`，`RewardProcessor.cs:8–37,164–253`；消耗品校验 `item07` 至 `potion.itemID` 的对应关系 |
| 发行编号、领取墓碑、`failed` 内诊断文本、满额保留和重试回空奖励 | 本地存储与兼容行为。原服对应规则 `待验证` |

经验值使用现有角色经验字段。消耗品使用现有道具库存，并由 `politic/support_item/getPotions` 读取。装备与武将发放规则 `待验证`。

## 本地验收

现有本地测试服回读了 65 个原表消耗品。工具发放同一个混合包裹后，`inbox/getParcels` 和 `inbox/resolveParcels` 均返回 200。领取后金币加 2、经验加 3、`potion0000101` 加 1。重复领取回空奖励，库存接口回读通过。新增奖励在原 PC 界面的展示仍待实测。经验和 16 个消耗品已有本地图标，其他消耗品图标属于资源缺口。
