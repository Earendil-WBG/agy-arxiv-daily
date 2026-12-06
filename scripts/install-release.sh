#!/usr/bin/env bash
set -euo pipefail

REPO="Earendil-WBG/agy-arxiv-daily"
PLUGIN_PARENT="${HOME}/.gemini/config/plugins"
PLUGIN_DIR="${PLUGIN_PARENT}/arxiv-daily"

VERSION="latest"
INSTALL_AUTOMATION=false
FORCE=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --version)
      if [[ $# -lt 2 ]]; then
        echo "Error: --version requires a value (e.g. v0.1.0)." >&2
        exit 1
      fi
      VERSION="$2"
      shift 2
      ;;
    --with-automation)
      INSTALL_AUTOMATION=true
      shift
      ;;
    --force)
      FORCE=true
      shift
      ;;
    -h|--help)
      echo "Usage: $0 [--version <tag>] [--with-automation] [--force]"
      exit 0
      ;;
    *)
      echo "Usage: $0 [--version <tag>] [--with-automation] [--force]" >&2
      exit 1
      ;;
  esac
done

for cmd in curl tar uv; do
  if ! command -v "${cmd}" >/dev/null 2>&1; then
    if [[ "${cmd}" == "uv" ]]; then
      echo "Error: 'uv' is required. Install it from https://docs.astral.sh/uv/ and retry." >&2
    else
      echo "Error: '${cmd}' is required." >&2
    fi
    exit 1
  fi
done

if [[ -L "${PLUGIN_DIR}" && "${FORCE}" != "true" ]]; then
  TARGET="$(readlink "${PLUGIN_DIR}" || true)"
  echo "Error: ${PLUGIN_DIR} is a symlink pointing to ${TARGET}." >&2
  echo "If you installed from a git clone, update via 'git pull && ./scripts/install.sh'." >&2
  echo "To replace the symlink with a standalone release install, re-run with --force." >&2
  exit 1
fi

if [[ "${VERSION}" == "latest" ]]; then
  DOWNLOAD_URL="https://github.com/${REPO}/releases/latest/download/arxiv-daily.tar.gz"
else
  TAG="${VERSION}"
  if [[ "${TAG}" != v* ]]; then
    TAG="v${TAG}"
  fi
  DOWNLOAD_URL="https://github.com/${REPO}/releases/download/${TAG}/arxiv-daily-${TAG}.tar.gz"
fi

TMP_DIR="$(mktemp -d)"
STAGING_DIR="${PLUGIN_PARENT}/.arxiv-daily.staging.$$"
BACKUP_DIR="${PLUGIN_PARENT}/.arxiv-daily.backup.$$"
SWAPPED=false

cleanup() {
  local rc=$?
  if [[ $rc -ne 0 && "${SWAPPED}" == "true" ]]; then
    rm -rf "${PLUGIN_DIR}" || true
    if [[ -e "${BACKUP_DIR}" || -L "${BACKUP_DIR}" ]]; then
      mv "${BACKUP_DIR}" "${PLUGIN_DIR}" || true
      echo "Restored previous plugin directory after failure." >&2
    fi
  fi
  rm -rf "${TMP_DIR}" "${STAGING_DIR}" || true
  exit $rc
}
trap cleanup EXIT

ARCHIVE_PATH="${TMP_DIR}/arxiv-daily.tar.gz"
echo "==> Downloading ${DOWNLOAD_URL}..."
curl -fsSL "${DOWNLOAD_URL}" -o "${ARCHIVE_PATH}"

mkdir -p "${PLUGIN_PARENT}"
tar -xzf "${ARCHIVE_PATH}" -C "${TMP_DIR}"

EXTRACTED_DIR="${TMP_DIR}/arxiv-daily"
if [[ ! -f "${EXTRACTED_DIR}/plugin.json" || ! -f "${EXTRACTED_DIR}/ui/dist/index.html" ]]; then
  echo "Error: downloaded archive is missing expected plugin files." >&2
  exit 1
fi

mv "${EXTRACTED_DIR}" "${STAGING_DIR}"

if [[ -e "${PLUGIN_DIR}" || -L "${PLUGIN_DIR}" ]]; then
  mv "${PLUGIN_DIR}" "${BACKUP_DIR}"
fi
mv "${STAGING_DIR}" "${PLUGIN_DIR}"
SWAPPED=true

INSTALL_ARGS=(--skip-ui)
if [[ "${INSTALL_AUTOMATION}" == "true" ]]; then
  INSTALL_ARGS+=(--with-automation)
fi

"${PLUGIN_DIR}/scripts/install.sh" "${INSTALL_ARGS[@]}"

if [[ -e "${BACKUP_DIR}" || -L "${BACKUP_DIR}" ]]; then
  rm -rf "${BACKUP_DIR}"
fi

echo "==> Installed arXiv Daily to ${PLUGIN_DIR}"
