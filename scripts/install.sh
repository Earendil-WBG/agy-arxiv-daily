#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PLUGIN_LINK="${HOME}/.gemini/config/plugins/arxiv-daily"
SIDECAR_DIR="${HOME}/.gemini/config/sidecars/arxiv-daily-digest"
INSTALL_AUTOMATION=false

for arg in "$@"; do
  case "$arg" in
    --with-automation) INSTALL_AUTOMATION=true ;;
    *) echo "Usage: $0 [--with-automation]" >&2; exit 1 ;;
  esac
done

"${ROOT_DIR}/scripts/build.sh"

mkdir -p "$(dirname "${PLUGIN_LINK}")"
if [[ -L "${PLUGIN_LINK}" || ! -e "${PLUGIN_LINK}" ]]; then
  ln -sfn "${ROOT_DIR}" "${PLUGIN_LINK}"
  echo "==> Linked plugin: ${PLUGIN_LINK} -> ${ROOT_DIR}"
else
  echo "Warning: ${PLUGIN_LINK} exists and is not a symlink; leaving it untouched." >&2
fi

if [[ "${INSTALL_AUTOMATION}" == "true" ]]; then
  TZ_NAME="${TZ:-}"
  if [[ -z "${TZ_NAME}" && -f /etc/timezone ]]; then
    TZ_NAME="$(cat /etc/timezone)"
  fi
  if [[ -z "${TZ_NAME}" ]]; then
    TZ_NAME="America/New_York"
  fi
  mkdir -p "${SIDECAR_DIR}"
  sed \
    -e "s|__HOME__|${HOME}|g" \
    -e "s|__TIMEZONE__|${TZ_NAME}|g" \
    "${ROOT_DIR}/examples/sidecar.template.json" > "${SIDECAR_DIR}/sidecar.json"
  echo "==> Installed scheduled automation template to ${SIDECAR_DIR}/sidecar.json (TZ=${TZ_NAME})"
  echo "    Enable 'Daily arXiv Research Digest' in Antigravity's Automations dashboard."
fi

echo "==> Done! Restart the 'arxiv-daily_reader' MCP server in Antigravity if already running."
