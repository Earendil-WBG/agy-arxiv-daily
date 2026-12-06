# AGENTS.md

This file provides guidance for AI coding agents working in the `agy-arxiv-daily` repository (Antigravity plugin ID: `arxiv-daily`).

## 1. Project Overview & Layout

`agy-arxiv-daily` (plugin ID `arxiv-daily`) is a local-first Antigravity Plugin, MCP App, and scheduled automation system for personalized daily arXiv digests weighted by Zotero library, past publications, and current research. It runs locally without requiring external LLM API keys.

```text
agy-arxiv-daily/
├── .github/workflows/
│   └── release.yml                    # Tag-triggered GitHub Release build & publish workflow (v*)
├── plugin.json                        # Antigravity plugin manifest (arxiv-daily)
├── mcp_config.json                    # Stdio MCP server "reader" (exposed as arxiv-daily_reader)
├── bin/arxiv-daily-server             # Launcher preferring server/.venv/bin/python, fallback uv run
├── assets/logo.svg                    # Plugin icon
├── scripts/
│   ├── build.sh                       # uv sync --no-dev + npm install && npm run build (or --skip-ui)
│   ├── install.sh                     # Installs/symlinks plugin to ~/.gemini/config/plugins/arxiv-daily
│   ├── package-release.sh             # Packages pre-built tar.gz/zip + SHA256SUMS for GitHub Releases
│   └── install-release.sh             # One-command pre-built release installer (requires uv only)
├── examples/
│   └── sidecar.template.json          # Scheduled 4:00 PM automation template & MCP access_grants
├── skills/arxiv-daily-digest/
│   └── SKILL.md                       # Agent workflow (Mode 1: Daily Digest + schema; Mode 2: Deep Paper Q&A)
├── server/                            # Python 3.11+ MCP server
│   ├── arxiv_daily_server.py          # MCPServer tools, ui://arxiv-daily/app.html resource, LS & clipboard helpers
│   ├── storage.py                     # Persistent Storage (config, publications, current_research, state, digests)
│   ├── arxiv_fetcher.py               # arXiv RSS/Atom fetching, update gate, lexical pre-scoring, Tier 3 feeds
│   ├── zotero_reader.py               # Read-only Zotero SQLite reader (Linux/macOS/WSL) + Web API fallback
│   ├── updater.py                     # GitHub Releases update checker (12h cache) & SHA-256 verified self-updater
│   ├── tests/test_core.py             # Backend unit tests (unittest / pytest)
│   ├── pyproject.toml
│   └── uv.lock
└── ui/                                # React 19 + TypeScript + Vite single-file MCP App
    ├── src/App.tsx                    # Main UI, MCP App SDK integration, Digest/Bookmarks/Profile/Settings tabs
    ├── src/types.ts                   # Shared TypeScript interfaces for digests, profile & config
    ├── src/presets.ts                 # Multi-discipline presets, arXiv categories & export sanitizer
    ├── src/components/ProfileTab.tsx  # Research profile (Zotero, publications, current research) & collection scope
    ├── src/components/SettingsTab.tsx # Feeds, output/Q&A, Zotero connection, automation & state controls
    ├── src/main.tsx
    ├── src/styles.css
    ├── index.html
    ├── tsconfig.json
    ├── vite.config.ts                 # vite-plugin-singlefile -> ui/dist/index.html
    └── package.json
```

## 2. Build, Test, and Development Commands

- **Full build (backend + frontend)**:
  ```bash
  ./scripts/build.sh
  ```
- **Install / symlink plugin locally**:
  ```bash
  ./scripts/install.sh
  # Optional: also install the 4:00 PM scheduled automation template
  ./scripts/install.sh --with-automation
  ```
- **Backend unit tests** (`pytest` is declared in `[dependency-groups].dev` in `server/pyproject.toml`; tests are written with stdlib `unittest` and discovered by both `pytest` and `unittest`):
  ```bash
  cd server && uv run pytest -v
  # or without dev dependencies (e.g., after `./scripts/build.sh` which runs `uv sync --no-dev`):
  cd server && .venv/bin/python -m unittest discover -s tests -v
  ```
- **Frontend typecheck & single-file build**:
  ```bash
  cd ui && npx tsc --noEmit
  cd ui && npm run build
  ```
- **Reloading changes in Antigravity**:
  - **Frontend (`ui/src/`)**: Run `cd ui && npm run build`, then reopen the **arXiv Daily** panel. No MCP server restart is needed because `_load_app_html()` reads `ui/dist/index.html` (or `ARXIV_DAILY_APP_HTML` if set) on each resource read.
  - **Backend (`server/`)**: Restart the `arxiv-daily_reader` MCP server in Antigravity's MCP Servers settings.

## 3. MCP Tool Architecture & Cross-Layer Contracts

`mcp_config.json` launches `bin/arxiv-daily-server --data-dir ${PLUGIN_DATA}`, exposing the `arxiv-daily_reader` server:

- **UI Resource**: `ui://arxiv-daily/app.html` (`mime_type="text/html;profile=mcp-app"`, `permissions: {"clipboardWrite": {}}`).
- **Entrypoint Tool**:
  - `open_arxiv_daily(date?)` — Registered with `PANE_META` (`aux_pane` and `global` entrypoints); returns `structured_content` (`dates`, `active_date`, `digest`, `bookmarks`, `config`, `server_capabilities`, `profile_summary`).
- **App-Only Tools** (`APP_ONLY_META`: `{"ui": {"visibility": ["app"]}}`, invoked from `ui/src/App.tsx` via `app.callServerTool`):
  - `app_get_digest`
  - `app_get_profile`
  - `app_save_profile`
  - `app_refresh_zotero`
  - `app_toggle_interaction`
  - `app_start_new_chat`
  - `app_copy_to_clipboard`
  - `app_reset_state`
  - `app_sync_automation`
  - `app_check_update`
  - `app_apply_update`
- **Model Tools** (used by interactive chat agents and scheduled automation):
  - `check_arxiv_updates`
  - `fetch_daily_candidates`
  - `save_daily_digest`
  - `fetch_paper_details`
  - `get_research_profile`
  - `update_research_profile`

### Schema Synchronization Rule
Any change to digest, paper, attribution, or profile fields must be kept synchronized across all five places:
1. `server/storage.py` — defaults (`DEFAULT_CONFIG`, `DEFAULT_CURRENT_RESEARCH_MD`), normalization, and persistence.
2. `server/arxiv_daily_server.py` — tool arguments and returned `structured_content` / JSON payloads.
3. `ui/src/types.ts` & `ui/src/App.tsx` — TypeScript interfaces (`DigestData`, `DigestPaper`, `AttributionDetail`, `ProfileConfig`, `ProfilePayload`, `InitialPayload`).
4. `skills/arxiv-daily-digest/SKILL.md` — expected JSON schema for Mode 1 digest generation.
5. `examples/sidecar.template.json` — if adding or renaming model tools used by scheduled runs, update `agent_permissions.access_grants`.

## 4. Critical Invariants & Pitfalls

- **Stdio MCP Transport**: `arxiv_daily_server.py` runs `mcp.run(transport="stdio")`. Never print logs or debug output to `stdout`; always write diagnostics to `sys.stderr`.
- **Personal Data Isolation & Privacy**: All user data (`config.json`, `publications.json`, `current_research.md`, `state.json`, `digests/*.json`) lives outside the repository in `--data-dir` / `ARXIV_DAILY_DATA_DIR` (default `~/.gemini/config/arxiv-daily-data`). Never commit personal profiles, `.sqlite*` files, `.env*`, or `digests/`.
- **Read-Only Zotero SQLite Access**: `server/zotero_reader.py` must always copy `zotero.sqlite` (and `-wal` / `-shm` sidecar files if present) into a temporary directory, open it via `sqlite3.connect(f"file:{dst}?mode=ro", uri=True)`, and clean up the temporary directory in `finally`. Never open or write to a live Zotero database in place.
- **Atomic Persistence & Interaction Preservation**: Keep `Storage._write_json()` using temp-file + atomic `replace()`, and ensure `Storage.save_digest()` continues preserving existing `bookmarked` and `feedback` fields when overwriting a digest for the same date.
- **Single-File UI Bundle**: `ui/vite.config.ts` uses `vite-plugin-singlefile` (`cssCodeSplit: false`, `inlineDynamicImports: true`) to emit a self-contained `ui/dist/index.html`. Do not introduce dynamic chunk splitting or external runtime asset URLs that fail inside the sandboxed MCP App iframe.
- **Host Capability & WSL Clipboard Fallbacks**: Preserve host theme/style syncing (`applyDocumentTheme`, `applyHostStyleVariables`), capability gating (`canMessage`, `canOpenLinks`, `server_capabilities.can_create_conversation`), and the 3-tier chat/copy fallback (`app.sendMessage` → `app_start_new_chat` → `app_copy_to_clipboard` with WSL PowerShell UTF-8 / `clip.exe` / Linux clipboard / copy modal).

## 5. Coding & Verification Guidelines

- **Python (`server/`)**: Target Python 3.11+, use `from __future__ import annotations` and explicit type annotations, keep sibling imports working regardless of CWD (`SERVER_DIR` on `sys.path`), and use explicit timeouts + `USER_AGENT` on `httpx` requests.
- **Frontend (`ui/`)**: Keep TypeScript `strict: true` clean, use React 19 functional components and hooks, and match the existing Chinese UI copy and prompt conventions where user-facing.
- **Git Commits**: Append an `Assisted-by: Antigravity:<model>` trailer (following the `<tool>:<model>` format, e.g. `git commit --trailer "Assisted-by: Antigravity:<model>"`) to AI-assisted commit messages.
- **Pre-completion Checklist**:
  1. Run `cd server && uv run pytest -v` (or `cd server && .venv/bin/python -m unittest discover -s tests -v` when dev dependencies are not installed; add unit tests in `server/tests/test_core.py` for backend changes).
  2. Run `cd ui && npx tsc --noEmit` (and `cd ui && npm run build` whenever `ui/` changes).
  3. Run `git status` to verify no personal data or stray build artifacts are staged or untracked.
- **Release & Changelog Checklist** (before pushing any `v*` release tag):
  1. Keep the release version synchronized across `plugin.json`, `server/pyproject.toml`, and `ui/package.json` (enforced by `scripts/package-release.sh`).
  2. Update `README.md` and `README-en.md` for any user-facing features, settings, or installation changes.
  3. Review and enrich the GitHub Release Notes (`body`), because the plugin's built-in updater displays them directly to users when a new version is available.
