# arXiv Daily — Antigravity MCP App & Scheduled Digest Plugin

**English** | [简体中文](./README-zh.md)

A personalized daily arXiv digest system built as a native **Antigravity Plugin + MCP App + Scheduled Automation** — running entirely on your local machine and using your Antigravity / Google AI subscription with no external LLM API key required.

## Highlights

- **Weighted 3-Source Research Profile (`1a` / `1b` / `1c`)**
  - **1a · Zotero Library**: Auto-detects and safely read-only copies `zotero.sqlite` on Linux, macOS, Windows, or **WSL → Windows** (never locks Zotero), with optional **Zotero Web API** fallback and include/exclude collection filters.
  - **1b · Past Publications**: Structured anchor list of your published papers.
  - **1c · Current Research**: Freely editable Markdown profile for ongoing projects, target models/methods, and negative filters.
- **3-Tier Daily Curation + Executive Briefing**
  - Top-level **executive briefing** (configurable length, default 200–400 words).
  - **Tier 1 (Core)**: Configurable primary arXiv categories (default `cond-mat.str-el`, with one-click presets for AI/ML, Quantum, HEP/Astro, Math, Bio/Chem) ranked by weighted relevance.
  - **Tier 2 (Cross-Section)**: Secondary categories with high potential connection.
  - **Tier 3 (Cross-Field Landmark)**: High-signal papers outside your field (via HuggingFace Daily Papers & alphaXiv trending feeds) filtered by a strict "Attention Is All You Need" standard.
- **Native Antigravity MCP App UI (4 Tabs: Digest / Bookmarks / Profile / Settings)**
  - Opens in both the **left sidebar** (full-page reader & historical archive) and the **conversation right side pane** (side-by-side reader with one-click **"Ask in Current Chat"** / **"Ask in New Chat"**).
  - Dedicated **Settings (设置)** tab for discipline presets, arXiv categories, paper counts & Q&A prompts, Zotero connection, scheduled automation time/timezone, state cache reset, and sanitized JSON config import/export.
  - Expandable per-paper attribution bars (`1a` / `1b` / `1c`), bookmarks, relevance feedback, and reliable OS clipboard copy fallback (including WSL → Windows UTF-8 clipboard).
- **Smart Daily Update Gate**
  - Scheduled runs check arXiv RSS first and exit cleanly on weekends, holidays, or already-processed announcement batches.

## Quick Install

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
3. Open the **研究画像 (Research Profile)** tab to adjust `1a/1b/1c` weights, add your past publications (`1b`), and customize your current research focus (`1c`).
4. If you installed or synced the scheduled automation, enable **Daily arXiv Research Digest** in Antigravity's **Automations** dashboard.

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
