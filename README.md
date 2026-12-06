# MailAgent Hub

Windows 端 **多邮箱聚合 + AI 识别分类 + 内置 Agent + MCP 自动化中枢**。

- 把 QQ / 163 / 学校邮箱通过 IMAP **只读**聚合到本机，用大模型把邮件抽取成结构化信息（分类、摘要、DDL、金额、关键链接、是否需回复）。
- 右栏内置对话式 Agent，能读邮件、调用 MCP 工具；一切会改变外部状态的动作（建日程、归档附件、保存草稿、发信）**先生成审批卡片，由你批准后才执行**。
- 一句话自然语言规则（"主题带面试的邮件标高紧急并建日程"）→ 解析预览 → 保存，新邮件入库时自动命中。
- 数据全部留在本机；演示模式使用独立工作区，一键重置，不碰真实邮箱。

## 架构

| 层 | 技术 |
|---|---|
| 桌面壳 | `pywebview`（WebView2 原生窗口），`desktop/app.py` |
| 前端 | React 19 + Vite + Tailwind CSS v4 + TypeScript（`frontend/`） |
| 后端 | FastAPI + SQLite + `imap-tools` + `mcp`（`backend/`），只监听 `127.0.0.1` |
| MCP | 3 个内置 stdio Server（`mcp_servers/`：邮件检索、日程 .ics、附件归档），可再接 http / sse 远程 Server |
| 契约 | `contracts/api.md`（45 个接口，版本 1.2.0）、`backend/schemas.py`、`SPEC.md` |

前端构建后由 FastAPI 同源托管（`frontend/dist`），页面只访问相对路径 `/api`，没有跨域。

## 环境要求

- Windows 10 / 11（需要 Microsoft Edge **WebView2 运行时**，Win11 与新版 Win10 自带）
- Python 3.10+
- Node.js 18+（仅构建前端时需要）

## 本地启动

### 第一次：一键安装

双击 **`setup.bat`**（创建 `.venv` → 安装 Python 依赖 → 安装并构建前端）。国内网络装依赖慢，可先在命令行设置镜像再运行：

```powershell
$env:PIP_INDEX_URL = "https://pypi.tuna.tsinghua.edu.cn/simple"
.\setup.bat
```

### 之后每次

| 脚本 | 作用 |
|---|---|
| **`start_desktop.bat`** | 启动桌面应用（推荐）。自动在 `127.0.0.1` 找空闲端口拉起后端并打开原生窗口；**关闭窗口即干净退出**，后端与全部 MCP 子进程一起结束 |
| `start_desktop.bat console` | 同上，但在当前窗口显示日志与报错（双击没反应时用它排查） |
| `start_web.bat` | 网页模式：固定 `http://127.0.0.1:8000`，用默认浏览器打开；关闭该命令行窗口或 `Ctrl+C` 退出 |
| `build_frontend.bat` | 只重新构建前端（改过 `frontend/src` 之后运行） |

后台日志：`%LOCALAPPDATA%\MailAgentHub\logs\desktop.log`。

### 开发模式（改前后端代码时）

```powershell
.\.venv\Scripts\python.exe -m backend.main          # 后端 http://127.0.0.1:8000
cd frontend; npm run dev                             # 前端 http://127.0.0.1:5173（/api 自动代理到 8000）
```

## 数据与配置位置

默认数据目录 `%LOCALAPPDATA%\MailAgentHub`（环境变量 `MAILAGENT_DATA_DIR` 可改）：

| 内容 | 位置 |
|---|---|
| 真实邮箱 / 演示邮箱数据库、附件、归档、日程、草稿 | `live\` 与 `demo\`（两个工作区互相隔离） |
| 大模型设置 | `settings.json`（API Key 用 Windows DPAPI 加密，界面不回显） |
| MCP 配置 | `mcp_config.json`（界面「MCP 插件配置」里可直接编辑） |
| 日志 | `logs\desktop.log` |

大模型也可用环境变量提供（优先于界面里保存的值）：`MAILAGENT_LLM_BASE_URL`、`MAILAGENT_LLM_API_KEY`、`MAILAGENT_LLM_MODEL`、可选 `MAILAGENT_LLM_TIMEOUT`。

## 比赛路演演示指南

### 赛前（现场开讲之前 5 分钟）

1. 双击 `start_desktop.bat`，窗口打开后顶栏会出现黄色 **「未配置 LLM」**。
2. 点它（或左栏 **LLM 模型配置**），填入商业 API 的 `Base URL`（到 `/v1` 为止）、`模型名称`、`API Key`，保存。可用弹窗里的「快速填入」。
3. 点击右上角 **「演示模式一键重置」**：清空并重新导入 20 封演示邮件，界面回到初始状态。
4. 点左栏 **一键 AI 分类 ▾ → 强制重新分类全部**，确认大模型链路通畅（顶栏黄色提示消失，邮件卡片上的来源标记显示 "LLM 抽取"）。
5. 现场网络不稳时：不配置 LLM 也能完整演示——分类会使用本地规则兜底（卡片标记为 "规则兜底"），Agent 对话与自然语言规则解析则需要模型。

### 开讲演示脚本（约 5 分钟）

| 步骤 | 操作 | 要讲的点 |
|---|---|---|
| ① 聚合与分类 | 左栏看账号（QQ / 163 / 学校）与 5 大分类，每类显示 **未读数** 与 **「急 N」** 紧急数；列表里看分类标签、紧急度、**DDL 倒计时**；滚到底部展开 **低优降噪** 折叠区 | 三个邮箱聚合；验证码 / 促销 / 订阅被自动降噪 |
| ② AI 结构化卡片 | 点「云帆智能 · 面试邀请」：顶部卡片显示 **摘要 / DDL / 关键链接**；点「云杉云 · 账单」看 **金额**；点附件下载 | 不用逐字读邮件；链接显示真实域名防钓鱼；HTML 邮件只在无脚本沙箱里看 |
| ③ Agent + 审批 | 右栏输入「帮我给当前这封面试邀请建个日程」：看 **思考 / 工具调用流式输出** → 出现 **审批卡片**（工具名 + JSON 参数）→ 点 **批准执行** → 卡片变绿显示 `.ics` 路径 | 写操作一律人工把关；批准前参数可见，批准后才执行 |
| ④ 自然语言规则 | 左栏 **自然语言规则** → 点示例「主题里带“面试”…」→ **解析预览** → 保存 → **应用到现有邮件** → 切到右栏 **审批动作** 页签，看到规则触发的待审批动作 | 一句话建自动化；条件 / 覆盖 / 动作都可视化，可编辑 JSON |
| ⑤ 回复草稿 | 在需要回复的邮件里点 **让 Agent 起草**，批准草稿审批后草稿出现在详情下方；也可自己「写回复」 | 演示工作区只存本地草稿**不真实发信**；真实邮箱才会走 SMTP 发送，且发送前有二次确认 |
| ⑥ MCP 可扩展 | 左栏 **MCP 插件配置**：开关各 Server、展开看工具列表与是否需审批；切到「配置文件」页签展示可直接编辑的 JSON | 标准 MCP：stdio / http / sse 都能接，现场可加新工具 |
| ⑦ 收尾复位 | 点右上角 **演示模式一键重置** | 一键回到初始，下一轮评委可重复演示 |

### 路演避坑

- **不要在演示工作区里添加真实账号**（界面会禁用 +）；要接真实邮箱请先在左栏点「退出演示，回到真实邮箱」。
- 真实邮箱使用 **IMAP 授权码**（QQ / 163 在网页版设置里生成），不是登录密码；同步为只读，不会改服务器上的已读状态、不删除邮件。
- 想演示批准后的真实效果：日程 `.ics` 与归档文件都落在数据目录的 `demo\calendar`、`demo\archive` 下，重置时一并清空。
- 关闭窗口即可退出；如果窗口异常没关，用 `start_desktop.bat console` 运行并 `Ctrl+C`。

## 测试

```powershell
.\.venv\Scripts\python.exe -m pytest -v     # 后端、MCP、Agent、桌面封装、前后端契约对账
cd frontend; npm test                        # 前端单元测试（SSE 解析、倒计时、事件归并）
cd frontend; npm run build                   # 类型检查 + 生产构建，必须零错误
```

`tests/test_frontend_contract.py` 会把前端 API 客户端逐条对照 `contracts/api.md` 的 45 个接口与 `backend/schemas.py` 的字段；`tests/test_desktop.py` 会真的拉起桌面后端并验证优雅退出与强杀后无 MCP 子进程残留。

## 已知限制

- 开发阶段只用本地假 LLM 与演示邮件验证过全链路，**真实大模型与真实邮箱（IMAP / SMTP）需要你用自己的 Key 与授权码在现场实测**。
- 仅支持 Windows（DPAPI 加密、WebView2）。
- 同一数据目录同时开两个实例会共用同一份 SQLite，建议只开一个。
