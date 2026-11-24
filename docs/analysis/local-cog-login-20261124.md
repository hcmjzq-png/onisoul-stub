# Cog本地票据适配闭环

S-07已修本地适配范围；外部Cog账号／密码校验没有接入。登录不是空成功：现有角色先通过认证接口申请120秒随机票据，原SessionKeeper.debugLoginCog→WebApiClient.debugLoginCog发送loginId/password，事务内创建绑定原账号与角色的真实sessions行。

字段来源：`bundle`为原请求loginId/password及响应token、now、playerId、isCreatedPlayer；原包装更新Token、SessionKeeper和Cookie。`待验证／本地兼容策略`为debug/localCogTicket、local-cog前缀、120秒有效期、256位随机秘密、SHA256存储及撤回语义。只本地允许无普通token的票据交换，云端仍拒绝；申请票据必须已有真实会话，不创建账号或角色，不使用外部Cog密码。

2026-11-24客户端网关原始时间：14:50:31申请票据、原Cog包装兑换成功，随后common/getPlayerParams读回原角色。MySQL会话数1→2，新会话绑定相同account/player。回退只删除该票据签发的新会话，resolve确认失效，会话数2→1。14:51:10客户端恢复原Token和Cookie，正常getPlayerParams成功，金钱76137及原角色保留，玩家基线除_revision外不变。

票据、会话插入和状态同一事务；并发同票据只创建一次，短期重试返回同一真实会话。错密码、过期、账号映射改变、已吊销会话和退役票据均拒绝；不会自动重新签发被吊销会话。票据有效期不因重试延长。每角色只保留一轮活动票据，回退可在过期后进行。桌面状态查询不暴露密码hash或会话token，公开文档无秘密；捕获器已有password/token脱敏。

F12兼容包SHA256 `5770e7799dd04146effea42e92ed7df0e30685b6a738407ea751c9c173c15e7d`，保留26744个其他方法和24个其他资源，F8/F9/F10/F11与收藏补丁保留。客户端包撤回顺序Cog→大合战→国力→付费→收藏→F8。没有新增404，资源累计仍61。

新增10项测试（8服务端、1客户端原包装二进制、1安装回退）；原鉴权／会话19项和行政门禁3项通过。全外部Cog服务、其他账号登录与真实第三方认证不在本地验收范围。
