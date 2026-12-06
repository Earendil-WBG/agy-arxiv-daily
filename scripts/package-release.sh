#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TAG=""
ALLOW_VERSION_MISMATCH=false

for arg in "$@"; do
  case "$arg" in
    --allow-version-mismatch) ALLOW_VERSION_MISMATCH=true ;;
    -h|--help)
      echo "Usage: $0 <version-tag> [--allow-version-mismatch]"
      exit 0
      ;;
    -*)
      echo "Unknown option: $arg" >&2
      echo "Usage: $0 <version-tag> [--allow-version-mismatch]" >&2
      exit 1
      ;;
    *)
      if [[ -z "${TAG}" ]]; then
        TAG="$arg"
      else
        echo "Unexpected argument: $arg" >&2
        exit 1
      fi
      ;;
  esac
done

if [[ -z "${TAG}" ]]; then
  echo "Usage: $0 <version-tag> [--allow-version-mismatch]" >&2
  exit 1
fi

VERSION="${TAG#v}"
PREBUILT_HTML="${ROOT_DIR}/ui/dist/index.html"
if [[ ! -f "${PREBUILT_HTML}" ]]; then
  echo "Error: ${PREBUILT_HTML} not found. Run ./scripts/build.sh first." >&2
  exit 1
fi

if [[ "${ALLOW_VERSION_MISMATCH}" != "true" ]]; then
  python3 - "${ROOT_DIR}" "${VERSION}" <<'PY'
import json
import sys
import tomllib
from pathlib import Path

root = Path(sys.argv[1])
expected = sys.argv[2]

plugin_ver = json.loads((root / "plugin.json").read_text(encoding="utf-8")).get("version")
ui_ver = json.loads((root / "ui" / "package.json").read_text(encoding="utf-8")).get("version")
pyproject = tomllib.loads((root / "server" / "pyproject.toml").read_text(encoding="utf-8"))
server_ver = (pyproject.get("project") or {}).get("version")

mismatches = []
if plugin_ver != expected:
    mismatches.append(f"plugin.json={plugin_ver!r}")
if server_ver != expected:
    mismatches.append(f"server/pyproject.toml={server_ver!r}")
if ui_ver != expected:
    mismatches.append(f"ui/package.json={ui_ver!r}")

if mismatches:
    sys.stderr.write(
        f"Error: version mismatch for tag {expected!r}: " + ", ".join(mismatches) + "\n"
        "Pass --allow-version-mismatch to override.\n"
    )
    sys.exit(1)
PY
fi

STAGE_DIR="$(mktemp -d)"
cleanup() {
  rm -rf "${STAGE_DIR}"
}
trap cleanup EXIT

PKG_DIR="${STAGE_DIR}/arxiv-daily"
mkdir -p "${PKG_DIR}/bin" "${PKG_DIR}/scripts" "${PKG_DIR}/server" "${PKG_DIR}/ui/dist"

cp "${ROOT_DIR}/plugin.json" "${PKG_DIR}/"
cp "${ROOT_DIR}/mcp_config.json" "${PKG_DIR}/"
cp "${ROOT_DIR}/LICENSE" "${PKG_DIR}/"
cp "${ROOT_DIR}/README.md" "${PKG_DIR}/"
cp "${ROOT_DIR}/README-en.md" "${PKG_DIR}/"

cp "${ROOT_DIR}/bin/arxiv-daily-server" "${PKG_DIR}/bin/"
cp -R "${ROOT_DIR}/assets" "${PKG_DIR}/assets"
cp -R "${ROOT_DIR}/skills" "${PKG_DIR}/skills"
cp -R "${ROOT_DIR}/examples" "${PKG_DIR}/examples"

cp "${ROOT_DIR}/scripts/build.sh" "${PKG_DIR}/scripts/"
cp "${ROOT_DIR}/scripts/install.sh" "${PKG_DIR}/scripts/"

cp "${ROOT_DIR}/server/"*.py "${PKG_DIR}/server/"
cp "${ROOT_DIR}/server/pyproject.toml" "${PKG_DIR}/server/"
cp "${ROOT_DIR}/server/uv.lock" "${PKG_DIR}/server/"

cp "${PREBUILT_HTML}" "${PKG_DIR}/ui/dist/index.html"

chmod +x "${PKG_DIR}/bin/arxiv-daily-server" \
         "${PKG_DIR}/scripts/build.sh" \
         "${PKG_DIR}/scripts/install.sh"

OUT_DIR="${ROOT_DIR}/dist-release"
rm -rf "${OUT_DIR}"
mkdir -p "${OUT_DIR}"

TAR_TAG="${OUT_DIR}/arxiv-daily-${TAG}.tar.gz"
TAR_LATEST="${OUT_DIR}/arxiv-daily.tar.gz"
ZIP_TAG="${OUT_DIR}/arxiv-daily-${TAG}.zip"

tar -czf "${TAR_TAG}" -C "${STAGE_DIR}" arxiv-daily
cp "${TAR_TAG}" "${TAR_LATEST}"

python3 - "${STAGE_DIR}" "${ZIP_TAG}" <<'PY'
import os
import stat
import sys
import zipfile
from pathlib import Path

stage_dir = Path(sys.argv[1])
zip_path = Path(sys.argv[2])

with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
    for path in sorted(stage_dir.rglob("*")):
        rel = path.relative_to(stage_dir).as_posix()
        if path.is_dir():
            continue
        info = zipfile.ZipInfo(rel)
        mode = stat.S_IMODE(path.stat().st_mode)
        info.external_attr = (stat.S_IFREG | mode) << 16
        info.compress_type = zipfile.ZIP_DEFLATED
        zf.writestr(info, path.read_bytes())
PY

if command -v sha256sum >/dev/null 2>&1; then
  (
    cd "${OUT_DIR}"
    sha256sum "arxiv-daily-${TAG}.tar.gz" "arxiv-daily.tar.gz" "arxiv-daily-${TAG}.zip" > SHA256SUMS.txt
  )
elif command -v shasum >/dev/null 2>&1; then
  (
    cd "${OUT_DIR}"
    shasum -a 256 "arxiv-daily-${TAG}.tar.gz" "arxiv-daily.tar.gz" "arxiv-daily-${TAG}.zip" > SHA256SUMS.txt
  )
else
  echo "Error: neither sha256sum nor shasum found." >&2
  exit 1
fi

echo "==> Packaged release artifacts in ${OUT_DIR}:"
ls -lh "${OUT_DIR}"
echo "==> Checksums:"
cat "${OUT_DIR}/SHA256SUMS.txt"
