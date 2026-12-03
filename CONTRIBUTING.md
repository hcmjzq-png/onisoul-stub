# 协作规范

当前工作从 [系统子项台账](docs/project-status/README.md) 领取，代码位置见
[业务索引](app/business/README.md)。每个功能 PR 更新对应子项的支持范围、接入、部署和验收记录；
历史研究报告保留当时基线，不作为当前进度的另一份总表。

## 分支模型

- `main`：受保护分支，**不允许直接推送**。
- `feature/<模块>-<任务>`：新功能 / 新接口，例如 `feature/login-session`。
- `bugfix/<现象>`：修复，例如 `bugfix/params-form-decode`。
- `codex/<任务>`：本机 Codex 独立工作树开发分支。
- 从最新 `origin/main` 切分支，完成后向 `main` 提 Pull Request。

## 审批与合并

- 免跑跨模型 AI 评审。提交 PR 前完成相关自动测试、`python tools/check_public_config.py` 安检和对应系统台账更新。PR 说明改动动机、关联任务或接口，提交后等待 GitHub CI 全绿。
- `Repository checks` 为 PR 和 main 推送提供两项固定检查。`public-config` 扫描当前跟踪文件，`full-regression` 执行 Python 与网页回归。owner 在 main 保护规则中选择这两个检查名称。
- 本地自测和 CI 通过后，联调改动可按本地同步规程装入既有测试服待验。云端正式服须获 owner 明确指令才可操作。
- 仓库 owner（`hcmjzq-png`）是唯一审批人与合并人。协作成员及 AI 代理严禁自行合并 PR。owner 审阅并完成适用的实机验收后合并，合并后清理特性分支与工作树。
- 强依赖的前序 PR 尚未合并时，开启后续任务前须显式说明依赖基线并提醒 owner 先审阅、合并前序 PR。禁止在本地测试服暗中混叠多条未合并分支。

## 提交信息

格式：`<type>: <摘要>`，type 取 `feat / fix / refactor / docs / test / chore`。

- 摘要一句话说清做了什么；动机放 PR 描述或正文。
- 一个提交只做一件事，不混进无关格式化。

## 代码约定

- Python 3.12+；优先标准库，新增依赖需写进 `requirements.txt` 并说明理由。
- 类型标注齐全；配置（含数据库密码、主机）一律走环境变量，不硬编码进代码。
- 会话 / 状态读写集中在 `sessions/`、`state/`，业务层只操作 dict，不直接拼 SQL。

## 入库排除

`data/`（运行数据）、`logs/`、游戏资源包、`.env`、`*.bak`、`__pycache__/` 均不入库。
`assets/pc/web/client` 中少量登录链路网页素材是已列明的例外，实际白名单见 `.gitignore`。

## 字段来源纪律（重要）

Stub 的响应字段必须可追溯，禁止把推测写成事实：

1. 每个新增响应字段在 `docs/api_schema.md` 标注来源：
   - `bundle`：来自客户端安装包内 bundle / 配置文件实测；
   - `待验证`：无直接证据，必须显式标注「待验证」，不得写成事实。
2. 不同来源结论冲突时，以客户端 bundle 实测为准并在文档注明分歧。
3. 初始数值（行动点、资源、武将、建筑等）未从客户端 bundle 核对前，不在代码里写死。

## 测试

- 协议层纯逻辑（信封解析、响应组装）必须有单测，放 `tests/`。
- DB 层设计为可替换存储，便于无 MySQL 环境跑单测；联调复用既有本地测试实例。
- bug按批处理，验证量按影响选择：小修重放失败请求并跑相关测试，客户端代表流程按批回归；扣费发奖、鉴权、并发和跨角色变化增加针对性验证。具体口径见[调试找bug与验收规则](docs/debug-acceptance.md)。
- 客户端待批次回归与服务端已修可同时记录。功能缺口、模拟实现及缺资源不能混算成真实业务bug已修；不要求一个bug一个提交或PR。
