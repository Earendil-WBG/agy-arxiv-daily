# arXiv Daily — Antigravity MCP App 与定时每日摘要插件

**简体中文** | [English](./README-en.md)

一个基于原生 **Antigravity Plugin + MCP App + 定时自动化（Scheduled Automation）** 构建的个性化每日 arXiv 摘要系统——完全运行在你的本地机器上，直接使用你的 Antigravity / Google AI 订阅，无需额外配置外部 LLM API Key。

## 核心特性

- **加权三源研究画像**
  - **Zotero 文献库**：自动检测并安全只读复制 `zotero.sqlite`，支持 Linux、macOS、Windows 以及 **WSL → Windows**（绝不锁定 Zotero），并支持可选的 **Zotero Web API** 回退及按集合包含/排除过滤。
  - **既往发表**：结构化的个人已发表论文锚点列表。
  - **当前研究**：可自由编辑的 Markdown 研究画像，记录在研项目、目标模型/方法以及负向过滤条件。
- **三级每日精选 + 导读简报**
  - 顶部 **导读简报（Executive Briefing）**（长度可配置，默认 200–400 字）。
  - **Tier 1（核心）**：可配置的主要 arXiv 分类（默认 `cond-mat.str-el`，内置 AI/ML、Quantum、HEP/Astro、Math、Bio/Chem 一键预设），按加权相关性排序。
  - **Tier 2（跨区相关）**：具有高潜在关联性的次要分类论文。
  - **Tier 3（跨界重磅）**：通过 HuggingFace Daily Papers 与 alphaXiv 热门趋势源获取本领域之外的高信号论文，以严格的 "Attention Is All You Need" 标准筛选。
- **原生 Antigravity MCP App 界面（4 个标签页：日报 / 收藏 / 研究画像 / 设置）**
  - 同时支持在**左侧边栏**（全页阅读器与历史归档）和**对话右侧边栏**（并排阅读，一键点击**「直接提问」** / **「新对话提问」**）中打开。
  - 独立的**「设置」**标签页，涵盖学科预设、arXiv 分类、论文数量与 Q&A 提示词、Zotero 连接、定时自动化时间与时区、状态缓存重置、脱敏后的 JSON 配置导入/导出，以及**内置版本检查与一键更新**（每 12 小时自动静默检测新版本，预打包安装支持校验后一键更新，源码安装自动保护并给出更新命令）。
  - 可展开的单篇论文推荐归因条（Zotero 文献库 / 既往发表 / 当前研究）、收藏、相关性反馈，以及可靠的系统剪贴板复制回退（含 WSL → Windows UTF-8 剪贴板支持）。
- **智能每日更新闸门**
  - 定时任务会先检查 arXiv RSS，在周末、节假日或已处理过的公告批次时干净退出，避免重复运行。

## 快速安装

### 方式一：预打包一键安装（推荐，无需 Node.js）

前置依赖：[`uv`](https://docs.astral.sh/uv/)（Python 3.11+ 由 `uv` 自动管理；不需要安装 Node.js）。

```bash
# 下载最新预打包版本并安装到 ~/.gemini/config/plugins/arxiv-daily
curl -fsSL https://raw.githubusercontent.com/Earendil-WBG/agy-arxiv-daily/main/scripts/install-release.sh | bash

# 可选：同时安装每日 16:00（4:00 PM）定时自动化模板
curl -fsSL https://raw.githubusercontent.com/Earendil-WBG/agy-arxiv-daily/main/scripts/install-release.sh | bash -s -- --with-automation
```

也可以直接从 [GitHub Releases](https://github.com/Earendil-WBG/agy-arxiv-daily/releases) 手动下载 `arxiv-daily-*.tar.gz`，解压到 `~/.gemini/config/plugins/arxiv-daily` 后运行 `./scripts/install.sh`（预打包版本会自动跳过 Node.js 构建）。

### 方式二：源码安装（适合二次开发）

前置依赖：Python 3.11+、[`uv`](https://docs.astral.sh/uv/)、Node.js 18+。

```bash
git clone https://github.com/Earendil-WBG/agy-arxiv-daily.git ~/Projects/agy-arxiv-daily
cd ~/Projects/agy-arxiv-daily

# 构建后端与单文件前端 UI，并软链接至 ~/.gemini/config/plugins/arxiv-daily
./scripts/install.sh

# 可选：同时安装每日 16:00（4:00 PM）定时自动化模板
./scripts/install.sh --with-automation
```

安装完成后，在 Antigravity 中：
1. 从左侧边栏或对话右侧边栏的 `+` 菜单打开 **arXiv Daily**。
2. 打开 **设置** 标签页，选择你的学科预设 / arXiv 分类、验证 Zotero 连接，并按需配置每日定时计划。
3. 打开 **研究画像** 标签页，调整各数据源权重、添加你的既往发表，并自定义当前研究重心。
4. 如果已安装或同步了定时自动化任务，请在 Antigravity 的 **Automations** 面板中启用 **Daily arXiv Research Digest**。

## 使用方式

由于本插件**不依赖任何外部 LLM API Key**，所有需要大模型推理的操作（日报筛选、中文摘要撰写、三源归因、单篇论文深度问答）均通过 Antigravity 的 **Agent 会话**完成——因此大部分核心触发操作需要依托当前对话或**新建一个会话**来运行。

### 1. 纯界面操作 vs. 需要会话运行的操作

- **纯界面本地操作（无需会话）**：
  - 阅读已生成的今日 / 历史日报，按 Tier 分层或关键词筛选；
  - 收藏论文（`★`）及提交相关性反馈（`👍` / `👎`）；
  - 编辑并保存「研究画像」和「设置」、刷新 Zotero 预览、导入导出脱敏 JSON 配置。
- **需要 Agent 会话的操作**：
  - 点击右上角**「手动生成」**或空状态页的**「立即生成第一期日报」**（含历史公告日补录）；
  - 点击论文卡片上的**「直接提问」** / **「新对话提问」** / **「复制提问」**进行深度追问；
  - 通过自然语言让 Agent 整理并录入既往发表论文等。

### 2. 两种打开入口的行为差异

- **从左侧边栏打开（独立全页视图 / Global View）**：
  该视图没有绑定具体对话（Antigravity 在全页视图下不提供向当前对话发消息的 `message` 能力）：
  - 在「手动生成」弹窗中提供**可编辑的生成指令**与**「复制生成指令」**按钮（若服务端具备本地会话接口，则自动升级为**「新对话生成」**）；点击复制后，新建一个对话粘贴（`Ctrl+V`）即可运行；
  - 论文提问按钮同样会在自动建新对话不可用时复制到剪贴板。
- **从对话右侧边栏 `+` 菜单打开（侧边栏视图 / Aux Pane）**：
  该视图直接绑定了当前所处的对话：
  - 在「手动生成」弹窗中点击**「新对话生成最新日报 / 该日日报 / 重新生成」**，会开启一个独立新对话执行生成，避免打断当前对话上下文；
  - 论文卡片支持**「直接提问」**（发送到当前对话）和**「新对话提问」**（另起独立对话）。
  - *注：如果在尚未发送过任何消息的空白新对话页面中打开右侧边栏，因会话尚未正式建立，行为会与左侧边栏一致（提供可编辑指令与复制到剪贴板，或自动新建后台对话）。*

### 3. 推荐日常用法

- **定时自动化生成（最省心）**：在「设置」标签页同步计划任务并在 Antigravity 的 **Automations** 面板中启用 **Daily arXiv Research Digest**。系统会按设定时间自动在后台会话中完成抓取、筛选与归档，平时直接点开左侧边栏即可阅读，无需每天手动新建会话。
- **在对话中直接触发**：你也可以随时新建一个对话，直接使用插件自带的预设提示词或自然语言触发（例如：`"立即检查 arXiv 更新并生成今日个性化摘要"`、`"把我的既往发表论文录入到研究画像中"`）。

## 项目结构

```text
agy-arxiv-daily/
├── plugin.json                      # Antigravity 插件清单
├── mcp_config.json                  # MCP 服务器配置（${PLUGIN_ROOT}、${PLUGIN_DATA}）
├── bin/arxiv-daily-server           # 启动脚本（优先使用 server/.venv，回退 uv run）
├── assets/logo.svg                  # 插件图标
├── skills/arxiv-daily-digest/       # Agent 工作流与论文深度问答技能
├── examples/sidecar.template.json   # 定时自动化模板
├── scripts/                         # build.sh 与 install.sh 构建安装脚本
├── server/                          # Python MCP 服务器、Zotero 读取器、arXiv 抓取与单元测试
└── ui/                              # React + TypeScript + @modelcontextprotocol/ext-apps
```

## 开发流程

- **前端修改（`ui/src/`）**：运行 `cd ui && npm run build`，然后重新打开 **arXiv Daily** 面板即可（无需重启 MCP 服务器）。
- **后端修改（`server/`）**：在 Antigravity 的 **MCP Servers** 设置中重启 `arxiv-daily_reader` 服务器。
- **运行单元测试**：
  ```bash
  cd server && uv run pytest
  ```

## 数据隐私

所有个人数据（Zotero 配置、过往发表、`current_research.md` 以及归档的 `digests/*.json`）均保存在本仓库之外的 Antigravity 插件专属数据目录（`${PLUGIN_DATA}`）中。切勿提交个人画像或 `.sqlite` 文件。

## 开源协议

MIT
