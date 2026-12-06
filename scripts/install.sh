#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PLUGIN_LINK="${HOME}/.gemini/config/plugins/arxiv-daily"
SIDECAR_DIR="${HOME}/.gemini/config/sidecars/arxiv-daily-digest"
INSTALL_AUTOMATION=false
SKIP_UI=false

for arg in "$@"; do
  case "$arg" in
    --with-automation) INSTALL_AUTOMATION=true ;;
    --skip-ui) SKIP_UI=true ;;
    *) echo "Usage: $0 [--with-automation] [--skip-ui]" >&2; exit 1 ;;
  esac
done

BUILD_ARGS=()
if [[ "${SKIP_UI}" == "true" ]]; then
  BUILD_ARGS+=(--skip-ui)
fi
"${ROOT_DIR}/scripts/build.sh" "${BUILD_ARGS[@]}"

mkdir -p "$(dirname "${PLUGIN_LINK}")"
CANON_ROOT="$(cd "${ROOT_DIR}" && pwd -P)"
if [[ -d "${PLUGIN_LINK}" && ! -L "${PLUGIN_LINK}" ]]; then
  CANON_TARGET="$(cd "${PLUGIN_LINK}" && pwd -P)"
  if [[ "${CANON_ROOT}" == "${CANON_TARGET}" ]]; then
    echo "==> Plugin is already installed in place at ${PLUGIN_LINK}"
  else
    echo "Warning: ${PLUGIN_LINK} exists and is not a symlink; leaving it untouched." >&2
  fi
elif [[ -L "${PLUGIN_LINK}" || ! -e "${PLUGIN_LINK}" ]]; then
  ln -sfn "${ROOT_DIR}" "${PLUGIN_LINK}"
  echo "==> Linked plugin: ${PLUGIN_LINK} -> ${ROOT_DIR}"
else
  echo "Warning: ${PLUGIN_LINK} exists and is not a symlink; leaving it untouched." >&2
fi

if [[ "${INSTALL_AUTOMATION}" == "true" ]]; then
  mkdir -p "${SIDECAR_DIR}"
  sed \
    -e "s|__HOME__|${HOME}|g" \
    "${ROOT_DIR}/examples/sidecar.template.json" > "${SIDECAR_DIR}/sidecar.json"
  echo "==> Installed scheduled automation template to ${SIDECAR_DIR}/sidecar.json (0 16 * * *, local time)"
  echo "    Enable 'Daily arXiv Research Digest' in Antigravity's Automations dashboard."
fi

echo "==> Done! Restart the 'arxiv-daily_reader' MCP server in Antigravity if already running."
