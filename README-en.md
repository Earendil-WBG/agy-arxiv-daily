# arXiv Daily — Antigravity MCP App & Scheduled Digest Plugin

[简体中文](./README.md) | **English**

> [!NOTE]
> The MCP App UI and agent prompt templates are currently in **Simplified Chinese only** (English UI localization is not yet implemented).

A personalized daily arXiv digest system built as a native **Antigravity Plugin + MCP App + Scheduled Automation** — running entirely on your local machine and using your Antigravity / Google AI subscription with no external LLM API key required.

## Highlights

- **Weighted 3-Source Research Profile**
  - **Zotero Library**: Auto-detects and safely read-only copies `zotero.sqlite` on Linux, macOS, Windows, or **WSL → Windows** (never locks Zotero), with optional **Zotero Web API** fallback and include/exclude collection filters.
  - **Past Publications**: Structured anchor list of your published papers.
  - **Current Research**: Freely editable Markdown profile for ongoing projects, target models/methods, and negative filters.
- **3-Tier Daily Curation + Executive Briefing**
  - Top-level **executive briefing** (configurable length, default 200–400 words).
  - **Tier 1 (Core)**: Configurable primary arXiv categories (default `cond-mat.str-el`, with one-click presets for AI/ML, Quantum, HEP/Astro, Math, Bio/Chem) ranked by weighted relevance.
  - **Tier 2 (Cross-Section)**: Secondary categories with high potential connection.
  - **Tier 3 (Cross-Field Landmark)**: High-signal papers outside your field (via HuggingFace Daily Papers & alphaXiv trending feeds) filtered by a strict "Attention Is All You Need" standard.
- **Native Antigravity MCP App UI (4 Tabs: Digest / Bookmarks / Profile / Settings)**
  - Opens in both the **left sidebar** (full-page reader & historical archive) and the **conversation right side pane** (side-by-side reader with one-click **"Ask in Current Chat"** / **"Ask in New Chat"**).
  - Dedicated **Settings (设置)** tab for discipline presets, arXiv categories, paper counts & Q&A prompts, Zotero connection, scheduled automation time/timezone, state cache reset, sanitized JSON config import/export, and **built-in update checks & one-click upgrades** (checks silently every 12 hours, verifies SHA-256 for prebuilt installs, and protects Git checkouts).
  - Expandable per-paper attribution bars (Zotero Library / Past Publications / Current Research), bookmarks, relevance feedback, and reliable OS clipboard copy fallback (including WSL → Windows UTF-8 clipboard).
- **Smart Daily Update Gate**
  - Scheduled runs check arXiv RSS first and exit cleanly on weekends, holidays, or already-processed announcement batches.

## Quick Install

### Option 1: Pre-built Release Install (Recommended, No Node.js Required)

Prerequisites: [`uv`](https://docs.astral.sh/uv/) (Python 3.11+ is managed automatically by `uv`; Node.js is not required).

```bash
# Download the latest pre-built release and install to ~/.gemini/config/plugins/arxiv-daily
curl -fsSL https://raw.githubusercontent.com/Earendil-WBG/agy-arxiv-daily/main/scripts/install-release.sh | bash

# Optional: also install the daily 4:00 PM scheduled automation template
curl -fsSL https://raw.githubusercontent.com/Earendil-WBG/agy-arxiv-daily/main/scripts/install-release.sh | bash -s -- --with-automation
```

You can also manually download `arxiv-daily-*.tar.gz` from [GitHub Releases](https://github.com/Earendil-WBG/agy-arxiv-daily/releases), extract it, and run `./scripts/install.sh` (prebuilt bundles automatically skip the Node.js UI build).

### Option 2: Install from Source (For Development)

Prerequisites: Python 3.11+, [`uv`](https://docs.astral.sh/uv/), and Node.js 18+.

```bash
git clone https://github.com/Earendil-WBG/agy-arxiv-daily.git ~/Projects/agy-arxiv-daily
cd ~/Projects/agy-arxiv-daily

# Build backend + single-file UI and symlink into ~/.gemini/config/plugins/arxiv-daily
./scripts/install.sh

# Optional: also install the daily 4:00 PM scheduled automation template
./scripts/install.sh --with-automation
```

Then in Antigravity:
1. Open **arXiv Daily** from the left sidebar or a conversation's side pane `+` menu.
2. Open the **设置 (Settings)** tab to pick your discipline preset / arXiv categories, verify your Zotero connection, and optionally configure your daily schedule.
3. Open the **研究画像 (Research Profile)** tab to adjust source weights, add your past publications, and customize your current research focus.
4. If you installed or synced the scheduled automation, enable **Daily arXiv Research Digest** in Antigravity's **Automations** dashboard.

## Usage & Session Workflow

Because this plugin uses **no external LLM API key** and relies on your Antigravity subscription, **most model-powered operations run inside an Antigravity Agent conversation** (often a newly created one):

### 1. In-UI Local Actions vs. Agent Session Actions
- **Directly in the UI (no conversation needed)**: Browse today's or archived digests, filter by tier or keyword, bookmark papers (`★`), submit relevance feedback (`👍`/`👎`), edit & save your Research Profile / Settings, refresh the Zotero preview, and import/export sanitized configs.
- **Requires an Agent conversation**: Clicking **「手动生成」(Manual Generate / Backfill)**, clicking **「直接提问」 / 「新对话提问」** on a paper card, or asking the agent in natural language to import/update your past publications.

### 2. Entrypoint Differences (Why a New Session Is Often Needed)
- **Left Sidebar (Global View)**: This standalone full-page view is **not bound to any active conversation** (Antigravity does not expose the `message` capability here). In the Manual Generate modal, it provides an **editable prompt box** and a **「复制生成指令」(Copy Prompt)** button (automatically upgrading to **「新对话生成...」(Generate in New Chat)** if the MCP server has access to local `ConversationService`); paper Q&A buttons likewise fall back to copying the prompt when direct chat creation is unavailable.
- **Conversation Right Side Pane `+` Menu (Aux Pane)**: When opened inside an existing conversation, the modal button becomes **「新对话生成...」(Generate in New Chat)**, launching a separate conversation so your current thread stays clean; on paper cards, **「直接提问」** sends to the current chat while **「新对话提问」** opens a new thread. *(Note: if opened on a blank new-chat page before any message is sent, it behaves like Global View with an editable prompt + copy fallback or background chat creation.)*

### 3. Recommended Daily Workflow
- **Scheduled Automation (Hands-Free)**: Enable **Daily arXiv Research Digest** in Antigravity's **Automations** dashboard so digests are generated automatically in the background at your scheduled time; you can simply open **arXiv Daily** from the left sidebar to read.
- **Direct Chat Prompts**: You can also start any conversation and use natural language (e.g., `"立即检查 arXiv 更新并生成今日个性化摘要"` or `"把我的既往发表论文录入到研究画像中"`).

## Project Layout

```text
agy-arxiv-daily/
├── plugin.json                      # Antigravity plugin manifest
├── mcp_config.json                  # MCP server config (${PLUGIN_ROOT}, ${PLUGIN_DATA})
├── bin/arxiv-daily-server           # Launcher (uses server/.venv or uv run)
├── assets/logo.svg                  # Plugin icon
├── skills/arxiv-daily-digest/       # Agent workflow & deep Q&A skill
├── examples/sidecar.template.json   # Scheduled automation template
├── scripts/                         # build.sh & install.sh
├── server/                          # Python MCP server, Zotero reader, arXiv fetcher, tests
└── ui/                              # React + TypeScript + @modelcontextprotocol/ext-apps
```

## Development Workflow

- **Frontend changes (`ui/src/`)**: Run `cd ui && npm run build`, then reopen the **arXiv Daily** panel (no MCP server restart needed).
- **Backend changes (`server/`)**: Restart the `arxiv-daily_reader` server in Antigravity's **MCP Servers** settings.
- **Run unit tests**:
  ```bash
  cd server && uv run pytest
  ```

## Data Privacy

All personal data (Zotero config, past publications, `current_research.md`, and archived `digests/*.json`) is stored outside this repository in Antigravity's per-plugin data directory (`${PLUGIN_DATA}`). Never commit personal profiles or `.sqlite` files.

## License

MIT
