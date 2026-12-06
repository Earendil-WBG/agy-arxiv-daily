#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKIP_UI=false

for arg in "$@"; do
  case "$arg" in
    --skip-ui) SKIP_UI=true ;;
    *) echo "Usage: $0 [--skip-ui]" >&2; exit 1 ;;
  esac
done

if ! command -v uv >/dev/null 2>&1; then
  echo "Error: 'uv' is required to install Python server dependencies." >&2
  echo "Install uv from https://docs.astral.sh/uv/ and retry." >&2
  exit 1
fi

echo "==> Installing Python server dependencies (uv sync --no-dev)..."
(cd "${ROOT_DIR}/server" && uv sync --no-dev)

PREBUILT_HTML="${ROOT_DIR}/ui/dist/index.html"
UI_PKG_JSON="${ROOT_DIR}/ui/package.json"

if [[ "${SKIP_UI}" == "true" ]] || { [[ -f "${PREBUILT_HTML}" ]] && [[ ! -f "${UI_PKG_JSON}" ]]; }; then
  if [[ ! -f "${PREBUILT_HTML}" ]]; then
    echo "Error: --skip-ui was specified, but pre-built UI bundle is missing at ${PREBUILT_HTML}." >&2
    exit 1
  fi
  echo "==> Using pre-built MCP App UI bundle: ${PREBUILT_HTML} (skipping Node.js build)"
else
  if ! command -v npm >/dev/null 2>&1; then
    echo "Error: 'npm' (Node.js 18+) is required to build the UI from source." >&2
    echo "If you do not want to install Node.js, download a pre-built GitHub Release instead." >&2
    exit 1
  fi
  echo "==> Installing & building MCP App UI bundle..."
  (cd "${ROOT_DIR}/ui" && npm install && npm run build)
fi

chmod +x "${ROOT_DIR}/bin/arxiv-daily-server"
echo "==> Build complete: ${PREBUILT_HTML}"
