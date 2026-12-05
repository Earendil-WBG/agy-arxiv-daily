#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "==> Installing Python server dependencies (uv sync --no-dev)..."
(cd "${ROOT_DIR}/server" && uv sync --no-dev)

echo "==> Installing & building MCP App UI bundle..."
(cd "${ROOT_DIR}/ui" && npm install && npm run build)

chmod +x "${ROOT_DIR}/bin/arxiv-daily-server"
echo "==> Build complete: ${ROOT_DIR}/ui/dist/index.html"
