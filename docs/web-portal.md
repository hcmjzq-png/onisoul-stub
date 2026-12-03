# 官网与管理后台（首版）

这是一套新增网页服务，旧启动器登录页、游戏 `/api/`、hosts 和游戏窗口尺寸保持原有行为。
前端 Vue 3 / TypeScript / Vite，后端 FastAPI；所有新网页接口使用 `/portal-api/`。

2026-11-18：已按用户授权在现有云服部署正式模式。公网入口使用 HTTPS，游戏代理继续使用 80。
生产数据库和预览数据库分开；管理员初始凭据保存在操作者本机私有配置目录，不入库。

同日修正官网首屏：原图左右武将分别显示，文案居中；主体构图限制在 1600px 内，避免超宽屏把右侧立绘推到屏幕边缘。
已检查 3440、1280、390 宽度。沿用同一张原版背景素材，通过静态前端版本切换上线，网页后端无需重启。

## 本机预览

在项目根目录执行：

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements-portal.txt
cd portal/web
pnpm install
pnpm run build
cd ../..
.venv\Scripts\python.exe -m portal.server --preview
```

官网 `http://127.0.0.1:18100/`，后台 `/admin`；点击“进入本地预览”即可试用。
已构建时，也可运行 `powershell -File tools/start_portal_preview.ps1`，启动器会复用已经运行的预览服务。
`--preview` 仅允许回环绑定、回环请求和本机 Host，不接受转发请求。不要把预览模式反代到公网或局域网。

预览公告仅写入 `data/portal/preview.sqlite3`，后台可编辑、保存草稿、发布、撤下、预览和置顶。
初始公告明确标注“预览公告”。正式模式使用另一个内容库 `content.sqlite3`，默认空公告。
SQLite 只存网站内容，不需要增加数据库常驻进程；游戏账号、角色、会话仍留在现有 MySQL。

### 本地测试服巨恶热控（未部署）

前端构建后，已有本地测试服健康可达时，用 `python -m portal.server --preview --local-gigantic` 或
`powershell -File tools/start_portal_preview.ps1 -LocalGigantic -NoBrowser` 显式启用，登录管理员访问 `/admin/gigantic`。
这个开关只启动Portal，不能启动／重启游戏服。支持一键30分钟场、大玄武教经／大菩仁、切换、立即进入结果期和恢复自动排期，显示场次来源与倒计时。
所有控制走正常巨恶引擎，复用发包目标门禁，另校验local-test／instance、直接回环、管理员、同源和CSRF；云端正式Portal不注册写接口。
详见[资格、收据、历史权益及验证边界](analysis/gigantic-step1-20261127.md)，原PC与Portal视觉操作待合并安装后批次回归。

### 本地测试服发包

已构建前端后，双击 `tools/start_local_parcels.cmd`。它启动已有配置的本地测试服和发包后台，就绪后用默认浏览器打开 `http://127.0.0.1:18100/admin/parcels`。点击「进入本地预览」建立本机管理会话。后台从已配置的本地游戏服务端加载发包代码，并在发放前核对现有 Stub 的本地实例身份。

按角色名或 ID 搜索，按道具名称或编号添加多项奖励，填写数量后预览、确认发放。确认接口按预览中的收件人与明细发放一个包裹，重复提交同一预览复用发行编号。游戏奖励字段沿用 [发包协议依据](parcel-admin.md#协议依据)。道具名读取本地表目录里的原版 `item07Message.json` 与 `item11Message.json`，通过物品表 `nameId` 对照。网页的收件人搜索和预览编号属于项目管理字段。

本机发包要求直连回环地址、管理会话与写入请求的 CSRF 校验。

本地浏览器实测按角色名和原道具名添加两项奖励，预览数量后提交。现有本地测试库生成 1 个待领取包裹及 1 条发行记录。后台回归覆盖未登录、跨会话预览、无 CSRF 和非本机转发请求。

发放后，游戏的 `inbox/getParcels` 可立即读取待领包裹。主城包裹提示读 `common/periodicInquiry.inboxParcel`，原 PC 客户端的 `PeriodicRounder.cs:13,39–47` 间隔为 900 秒。密书箱提示消费另一字段 `unreadMail`，见 `PoliticFriendBoard.cs:86–119`。本地实测现有角色有 1 件待领取，Stub 轮询回包返回同样的计数。

发包目录和游戏收件箱共用 `/client/assets/item/` 下的 CRC32 PNG。Unity 原生物品栏通过 `InventoryItemInventoryItem.cs:59–69` 与 `Loader.cs:114–144` 请求独立的道具 AssetBundle。当前目录 70 项，21 项有网页 PNG，49 项缺这张图片。按原图名、CRC32 文件名和原生 MD5 包名检查了已知本地资产库与缓存，未找到这 49 项的对应素材。目录根据文件是否存在逐次判断，文件补齐后，重新打开面板即可显示。

### 云端正式服发包

正式管理后台登录后进入「包裹发放」，预览会标明「云端正式服」。收件角色来自 `onisoul_live`，目录沿用正在部署的游戏版本支持的奖励。当前正式 Stub 支持金币、木材、粮食、铁矿四项。

门户通过 `ONI_PORTAL_PARCEL_CLOUD_INSTANCE` 绑定正式 Stub 的实例 ID，在搜索、预览和提交前核对其回环健康接口。正式发包沿用 HTTPS 管理会话、CSRF 校验和同一预览的发行编号。`ONI_DB_USER` / `ONI_DB_PASSWORD` 使用专用发包账号，只授予 `players` 的 `SELECT` 和 `state_json`、`updated_at` 两列的 `UPDATE`，管理统计继续使用 `ONI_PORTAL_DB_*` 的只读账号。关闭发包入口时移除实例 ID 配置并重启门户。

## 数据口径与资源限制

- 统计与玩家查询只读：注册账号来自 `users`，已建角色来自 `players`；活跃角色来自最近 5 分钟且未过期的 `sessions.player_id` 去重。
- 统计不调用原 `sessions.list_sessions()`，避免其清理过期会话的写操作，也不返回任何游戏 token 或完整存档。
- MySQL 使用只读事务，连接/读取超时 2 秒，SELECT 执行时限 1.5 秒。可用 `ONI_PORTAL_DB_USER/PASSWORD` 指定专用只读账号，地址沿用 `ONI_DB_*`。
- 缺表或连库失败显示未知，不显示伪造的零。后台主机数据属于网页服务所在机器；本机预览不代表云服。
- 主机指标与游戏统计共享 15 秒缓存；访问后台时更新，无后台页面访问时不轮询。内存中最多保留 60 个采样点。
- 接口覆盖读取网页进程加载的游戏注册表并缓存；游戏代码发布后需重启网页 API 刷新该项。专用处理器数量不代表完整玩法数量。
- proxy80 与 Stub 仅做固定目标 TCP 探测；客户端、hosts 显示“需本地检查”。本版没有接入游戏请求日志、接口错误率、延迟分布和历史在线趋势。
- 网页 API 单进程，最多 24 个并发连接；管理会话最多 32 个，8 小时到期。请求正文上限 128 KiB。
- 前端在本机打包，云服只部署 `dist`；systemd 示例给网页进程设置 160 MiB 高水位和 256 MiB 硬上限，实际用量需要在 Linux 上复核。

## 云端部署准备

现有游戏链路仍为“客户端 → hosts → proxy80:80 → Stub:18080”。新增网页走 HTTPS:443 → Nginx → 网页 API:18100。
本地预览不会部署或改动云端，也不会修改局域网环境配置。下面 Nginx 是可选部署示例；本次实际使用 Caddy 自动管理证书。

1. 上传前端构建产物与 `portal/` Python 包，安装 `requirements-portal.txt`。
2. 创建 `/opt/onisoul/data/portal`，归服务运行用户（示例为 `ubuntu`）所有。
3. 运行 `python -m portal.server --hash-password`，交互生成管理员密码哈希（至少 12 字符）。
4. 参考 `deploy/portal.env.example` 创建 `/etc/onisoul/portal.env`（root 所有，权限 600），填写真实域名、密码哈希与游戏只读数据库凭据。不要把秘密放进命令行或 Git。
5. 根据实际 Python 环境和服务用户调整 `deploy/onisoul-portal.service`；正式启动省略 `--preview`。生产 Cookie 强制 Secure，需 HTTPS。
6. 按实际域名和证书调整 `deploy/portal-nginx.conf.example`，只绑定 443；确保现有 proxy80 继续占用 80。
7. 上述 Nginx 文件仍是可选示例，本次使用下述 Caddy 配置。采用 Nginx 时，先检查配置和当前游戏延迟、可用内存，再启用服务。

实际部署使用独立网页发布目录和 Python 虚拟环境，通过 `PYTHONPATH` 读取当前游戏服务端模块，避免用本机旧版本覆盖云端游戏代码。
网站内容使用独立 SQLite；游戏统计使用专用 MySQL 账号，仅授予 `users/accounts/players/sessions` 四张表的 SELECT。
正式内容库发布了一篇官网上线公告，没有拷贝带“本地预览”字样的演示公告。

HTTPS 入口参考 `deploy/portal-Caddyfile.example`，关闭 HTTP 重定向及 HTTP-01，只用 443 的 TLS-ALPN-01 申请/续期证书；
原因是现有游戏代理占用 80，发布时无需重启游戏服务。配置含义见 [Caddy TLS 文档](https://caddyserver.com/docs/caddyfile/directives/tls#issuers)。
网站 API 仍只监听回环 18100，静态文件由 Caddy 读取独立公开目录；凭据与 SQLite 均不放入公开目录。
分享网站建议使用完整 `https://` 链接；80 端口继续服务游戏兼容链路，并对官网域名提供以下跳转。

### 手机 HTTP 入口修复

手机直接输入裸域名时可能先使用 HTTP。此前所有 80 端口请求都进入游戏 Stub，官网根路径被 302 到旧登录页。
现在新增 `portal.proxy_gateway` 包装原 `tools.proxy80.Handler`，由 `ONI_PORTAL_REDIRECT_ORIGIN` 指定唯一官网域名：

- 官网 Host 的 GET/HEAD 返回 308，进入固定的 HTTPS 官网源站；保留 `/admin`、`/news` 路径。
- 已打开的旧客户端登录页、`client/app.html` 等游戏路径回到官网首页，丢弃原游戏查询参数，避免将 token 带入官网地址。
- 原游戏 Host、IP 直连、POST 继续调用原代理处理器，保留现有抓包脱敏和连接配置。
- 本机/局域网代理默认不设置这个变量，因此保持原转发。本次只给云端代理添加专用 systemd drop-in。

配置示例为 `deploy/portal-proxy-redirect.conf.example` 和 `deploy/portal-proxy.env.example`。
采用包装入口不覆盖云端游戏代理源文件；发布只重启 80 代理，Stub 和数据库无需重启。
移除该 drop-in 并重新加载/重启代理即可恢复旧入口。仅在本机运行模拟上游测试，云端只做 Host 路由与健康检查。
本次发布已验证官网 HTTP 返回 308、旧登录地址回到 HTTPS 首页、原游戏域名健康接口与登录页仍正常；Stub 和 MySQL PID 未变化。

正式发布验收：公网首页、JS/CSS、原版背景和公告接口均返回 200；证书校验通过。
管理员登录、Secure Cookie、云端真实统计及玩家只读查询已验证；匿名管理请求返回 401，预览登录返回 403。
公网浏览器已检查首页、正式公告正文与管理员登录页；正式页面不存在“进入本地预览”按钮。
网站启用步骤前后核对过游戏 Stub/代理 PID 一致，本发布脚本没有重启游戏服务。
后续最终验收观察到 Stub 在 00:08:33 另行重启一次，来源未在本任务追踪；当时代理持续运行，健康检查正常，未发现 OOM 记录。
网站 API 与 HTTPS 网关的 cgroup 内存合计约 52 MiB（当次采样），可用内存约 664 MiB。
没有在云端运行完整游戏回归或修改玩家存档。

前端下载链接仅在设置 `ONI_PORTAL_DOWNLOAD_URL` 后启用；未设置时提示“下载尚未开放”，不创建虚假下载文件。
站点以爱好者复刻项目标识，原版武将背景来自仓库内 `assets/pc/web/client/img/bg_body.jpg`；名称与美术归原权利人所有。

## 新增网页接口

以下是本次新增的门户接口设计，不是逆向发现的游戏接口或游戏字段。

| 接口 | 用途 | 权限 |
| --- | --- | --- |
| GET `/portal-api/public/config` | 预览标志与实际下载 URL | 公开 |
| GET `/portal-api/public/announcements` | 已发布公告，分页与分类 | 公开 |
| GET `/portal-api/public/announcements/{id}` | 已发布公告正文 | 公开 |
| POST `/portal-api/auth/login` | 管理员登录 | 同源 + 限流 |
| POST `/portal-api/auth/preview` | 本机预览会话 | 仅回环预览 |
| GET `/portal-api/auth/session` | 当前会话与 CSRF 令牌 | 管理员 |
| POST `/portal-api/auth/logout` | 注销会话 | 管理员 + CSRF |
| GET `/portal-api/admin/overview` | 当前主机、注册表、游戏统计 | 管理员 |
| GET `/portal-api/admin/players` | 账号/角色只读查询与分页 | 管理员 |
| GET `/portal-api/admin/announcements` | 全状态公告，分页 | 管理员 |
| POST `/portal-api/admin/announcements` | 新建公告 | 管理员 + CSRF |
| PUT `/portal-api/admin/announcements/{id}` | 编辑、发布、撤下公告 | 管理员 + CSRF |

公告正文仅作为纯文本渲染；不执行 HTML。公告字段为标题、摘要、正文、分类、状态、置顶标志和时间；状态为 draft / published / archived。

## 验证

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements-portal-test.txt
& .\.venv\Scripts\python.exe -m unittest tests.test_portal -v
cd portal/web
pnpm run build
```

原游戏的标准测试环境不强制安装网页依赖；未安装可选依赖时，门户测试显示跳过。
