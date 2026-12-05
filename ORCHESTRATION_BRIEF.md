# MailAgent Hub — 编排总纲（给主代理 Opus）

你现在是本项目的总架构师与编排者（Conductor）。我们将基于 Orca 的多 Worktree 机制并行开发 Windows 端「多邮箱聚合 + AI 识别分类 + 内置 Agent + MCP 自动化中枢」。

## 一、产品与技术栈约束
- **定位**：本地优先、隐私安全的个人邮件自动化中枢（不上传邮箱凭证到第三方服务器）。
- **后端**：Python (`FastAPI` + `SQLite` + `imap-tools` + `PyMuPDF` + `fastmcp` / `mcp` + OpenAI-compatible SDK)。
- **前端**：React + Vite + Tailwind CSS (TypeScript)。
- **桌面壳**：Wave 3 再用 `pywebview` 或轻量 `Electron` 封装 Windows 窗口。
- **4 个核心 MVP 能力**：
  1. 多邮箱 IMAP 同步（QQ / 163 / 学校邮箱）+ 本地 SQLite 存储 + **20 封逼真脱敏 `.eml` 演示邮件与一键导入/重置**。
  2. AI 结构化分类（求职实习 / 学业科研 / 账单发票 / 重要通知 / 低优降噪）+ 关键要素抽取（DDL、链接、金额、紧急度、一句话摘要）+ 自然语言自定义规则。
  3. 内置 Agent + 可插拔 MCP 引擎（支持 `stdio` 与 `HTTP`），自带 3 个本地 `fastmcp` Server：
     - `file_archiver`：按分类和日期把附件归档到本地目录并生成摘要 Markdown
     - `calendar_ics`：根据 DDL 生成 `.ics` 日程文件
     - `mail_tools`：跨邮箱检索、多封邮件总结、生成回复草稿
     并实现 **Human-in-the-Loop 审批状态机**（`pending -> approved -> executed / rejected`）。
  4. 三栏式桌面控制台（左：账号与分类；中：邮件列表与 AI 卡片；右：内置 Agent SSE 流式对话 + MCP 审批卡片）+ MCP 配置管理弹窗。

## 二、工作纪律（严格遵守）
1. **Wave 0（主 Worktree 定契约，先做完再并行）**：
   - 在当前主 worktree 编写 `SPEC.md`、`contracts/api.md`、`backend/schemas.py`、`contracts/mcp_config.example.json` 以及各模块空目录骨架，并 `git commit`。
2. **Wave 1（只编排不代写，4 路 Child Worktree 并行）**：
   - 使用 `orca worktree create --parent-worktree active` 开出 4 个互不重叠的子 worktree 并分别启动子 Agent（优先选用 Sonnet 或编码主力模型以节省主代理额度）：
     1. `feat/mail-sync`：独占 `backend/mail/`、`backend/db/`、`fixtures/`
     2. `feat/mcp-servers`：独占 `mcp_servers/`
     3. `feat/agent-engine`：独占 `backend/agent/`
     4. `feat/frontend-ui`：独占 `frontend/`（先做 Mock 模式，`npm run build` + Orca 内置浏览器自检）
   - **严禁亲自编写这 4 个模块的业务实现代码**。
   - 每个子 Agent 任务书必须强制写明：
     - 必读 `SPEC.md` 与 `contracts/`
     - 严格目录边界（禁止修改独占目录外文件与公共契约，缺字段必须停下上报）
     - 退出前必跑通验收命令（`pytest` / MCP 握手脚本 / `npm run build`）
     - 回传摘要不超过 15 行（变更文件、验收结果、遗留问题）。
3. **Wave 2（集成与端到端 QA）**：
   - 验收并合并 Wave 1 分支后，派集成 Agent 接线 `backend/main.py`、切回真实后端、跑通端到端链路并用 Orca 内置浏览器做视觉与交互 QA。
4. **Wave 3（Windows 桌面套壳与演示兜底）**：
   - 单独开 worktree 在 `desktop/` 完成 Windows 桌面封装与“演示模式一键重置”按钮。
