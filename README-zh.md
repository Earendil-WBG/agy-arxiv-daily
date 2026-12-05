# arXiv Daily — Antigravity MCP App 与定时每日摘要插件

[English](./README.md) | **简体中文**

一个基于原生 **Antigravity Plugin + MCP App + 定时自动化（Scheduled Automation）** 构建的个性化每日 arXiv 摘要系统——完全运行在你的本地机器上，直接使用你的 Antigravity / Google AI 订阅，无需额外配置外部 LLM API Key。

## 核心特性

- **加权三源研究画像（`1a` / `1b` / `1c`）**
  - **1a · Zotero 文献库**：自动检测并安全只读复制 `zotero.sqlite`，支持 Linux、macOS、Windows 以及 **WSL → Windows**（绝不锁定 Zotero），并支持可选的 **Zotero Web API** 回退及按集合包含/排除过滤。
  - **1b · 过往发表**：结构化的个人已发表论文锚点列表。
  - **1c · 当前研究**：可自由编辑的 Markdown 研究画像，记录在研项目、目标模型/方法以及负向过滤条件。
- **三级每日精选 + 导读简报**
  - 顶部 **导读简报（Executive Briefing）**（长度可配置，默认 200–400 字）。
  - **Tier 1（核心）**：可配置的主要 arXiv 分类（默认 `cond-mat.str-el`，内置 AI/ML、Quantum、HEP/Astro、Math、Bio/Chem 一键预设），按加权相关性排序。
  - **Tier 2（跨区相关）**：具有高潜在关联性的次要分类论文。
  - **Tier 3（跨界重磅）**：通过 HuggingFace Daily Papers 与 alphaXiv 热门趋势源获取本领域之外的高信号论文，以严格的 "Attention Is All You Need" 标准筛选。
- **原生 Antigravity MCP App 界面（4 个标签页：日报 / 收藏 / 研究画像 / 设置）**
  - 同时支持在**左侧边栏**（全页阅读器与历史归档）和**对话右侧边栏**（并排阅读，一键点击**「直接提问」** / **「新对话提问」**）中打开。
  - 独立的**「设置」**标签页，涵盖学科预设、arXiv 分类、论文数量与 Q&A 提示词、Zotero 连接、定时自动化时间与时区、状态缓存重置，以及脱敏后的 JSON 配置导入/导出。
  - 可展开的单篇论文推荐归因条（`1a` / `1b` / `1c`）、收藏、相关性反馈，以及可靠的系统剪贴板复制回退（含 WSL → Windows UTF-8 剪贴板支持）。
- **智能每日更新闸门**
  - 定时任务会先检查 arXiv RSS，在周末、节假日或已处理过的公告批次时干净退出，避免重复运行。

## 快速安装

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
3. 打开 **研究画像** 标签页，调整 `1a/1b/1c` 权重、添加你的过往发表（`1b`），并自定义当前研究重心（`1c`）。
4. 如果已安装或同步了定时自动化任务，请在 Antigravity 的 **Automations** 面板中启用 **Daily arXiv Research Digest**。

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
