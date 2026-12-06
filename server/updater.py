"""Plugin self-update checking and safe pre-built release application."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

GITHUB_REPO = "Earendil-WBG/agy-arxiv-daily"
RELEASES_LATEST_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_REPO}/releases"
INSTALL_RELEASE_RAW_URL = (
    f"https://raw.githubusercontent.com/{GITHUB_REPO}/main/scripts/install-release.sh"
)
UPDATE_CHECK_TTL_SECONDS = 12 * 3600
USER_AGENT = "agy-arxiv-daily-updater/0.1"
ALLOWED_DOWNLOAD_HOSTS = frozenset(
    {
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    }
)

_SEMVER_RE = re.compile(
    r"^[vV]?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:-([0-9A-Za-z.\-]+))?(?:\+.*)?$"
)

_TOP_LEVEL_FILES = ("plugin.json", "mcp_config.json", "LICENSE", "README.md", "README-en.md")
_MANAGED_DIRS = ("bin", "assets", "skills", "examples", "scripts")
_SERVER_META_FILES = ("pyproject.toml", "uv.lock")


def parse_semver(version: str | None) -> tuple[int, int, int, int, str]:
    """Parse a semantic version string into a comparable tuple."""
    raw = str(version or "").strip()
    m = _SEMVER_RE.match(raw)
    if not m:
        return (0, 0, 0, 0, raw)
    major = int(m.group(1))
    minor = int(m.group(2) or 0)
    patch = int(m.group(3) or 0)
    prerelease = m.group(4) or ""
    is_final = 0 if prerelease else 1
    return (major, minor, patch, is_final, prerelease)


def is_newer_version(latest: str | None, current: str | None) -> bool:
    """Return True iff `latest` is strictly newer than `current`."""
    clean_latest = str(latest or "").strip().lstrip("vV")
    if not clean_latest:
        return False
    return parse_semver(clean_latest) > parse_semver(current)


def get_local_plugin_info(plugin_root: Path) -> dict[str, Any]:
    """Read local plugin version and detect git vs prebuilt release installation."""
    manifest_path = plugin_root / "plugin.json"
    current_version = "0.0.0"
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            ver = str(manifest.get("version") or "").strip().lstrip("vV")
            if ver:
                current_version = ver
        except (OSError, json.JSONDecodeError):
            pass

    is_git = (plugin_root / ".git").exists()
    install_mode = "git" if is_git else "release"
    can_self_update = not is_git
    manual_update_cmd = (
        f"cd {plugin_root} && git pull && ./scripts/install.sh"
        if is_git
        else f"curl -fsSL {INSTALL_RELEASE_RAW_URL} | bash"
    )
    return {
        "current_version": current_version,
        "install_mode": install_mode,
        "can_self_update": can_self_update,
        "plugin_root": str(plugin_root),
        "manual_update_cmd": manual_update_cmd,
    }


def _read_cache(cache_path: Path) -> dict[str, Any]:
    if not cache_path.exists():
        return {}
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _write_cache(cache_path: Path, data: dict[str, Any]) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_suffix(cache_path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(cache_path)


def _compose_status(
    local_info: dict[str, Any],
    cached: dict[str, Any],
    *,
    ok: bool = True,
    from_cache: bool = True,
    message: str | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    latest_version = cached.get("latest_version")
    current_version = local_info["current_version"]
    return {
        "ok": ok,
        "current_version": current_version,
        "latest_version": latest_version,
        "latest_tag": cached.get("latest_tag"),
        "update_available": is_newer_version(latest_version, current_version),
        "install_mode": local_info["install_mode"],
        "can_self_update": local_info["can_self_update"],
        "plugin_root": local_info["plugin_root"],
        "manual_update_cmd": local_info["manual_update_cmd"],
        "release_url": cached.get("release_url") or RELEASES_PAGE_URL,
        "release_notes": cached.get("release_notes"),
        "published_at": cached.get("published_at"),
        "tarball_url": cached.get("tarball_url"),
        "tarball_name": cached.get("tarball_name"),
        "checksums_url": cached.get("checksums_url"),
        "checked_at": cached.get("checked_at"),
        "from_cache": from_cache,
        "message": message if message is not None else cached.get("message"),
        "error": error,
    }


def get_cached_update_status(plugin_root: Path, cache_path: Path) -> dict[str, Any]:
    """Return cached update status without performing network requests."""
    local_info = get_local_plugin_info(plugin_root)
    cached = _read_cache(cache_path)
    return _compose_status(local_info, cached, ok=True, from_cache=True)


def _pick_release_assets(assets: Any, tag_name: str) -> tuple[str | None, str | None, str | None]:
    if not isinstance(assets, list):
        return None, None, None
    preferred_tar = f"arxiv-daily-{tag_name}.tar.gz"
    fallback_tar = "arxiv-daily.tar.gz"
    tar_url: str | None = None
    tar_name: str | None = None
    checksums_url: str | None = None

    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "").strip()
        url = str(asset.get("browser_download_url") or "").strip()
        if not name or not url:
            continue
        if name == preferred_tar:
            tar_url, tar_name = url, name
        elif name == fallback_tar and tar_url is None:
            tar_url, tar_name = url, name
        elif name == "SHA256SUMS.txt":
            checksums_url = url
    return tar_url, tar_name, checksums_url


def check_for_updates(
    plugin_root: Path,
    cache_path: Path,
    *,
    force: bool = False,
    now_ts: float | None = None,
    http_client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Check GitHub Releases for a newer plugin version, respecting a 12-hour cache."""
    local_info = get_local_plugin_info(plugin_root)
    cached = _read_cache(cache_path)
    now = time.time() if now_ts is None else float(now_ts)

    if not force:
        checked_ts = cached.get("checked_at_ts")
        if isinstance(checked_ts, (int, float)) and 0 <= (now - float(checked_ts)) < UPDATE_CHECK_TTL_SECONDS:
            return _compose_status(local_info, cached, ok=True, from_cache=True)

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json",
    }
    ctx = (
        nullcontext(http_client)
        if http_client is not None
        else httpx.Client(timeout=10.0, follow_redirects=True)
    )
    try:
        with ctx as client:
            resp = client.get(RELEASES_LATEST_API, headers=headers)
    except Exception as exc:
        return _compose_status(
            local_info,
            cached,
            ok=False,
            from_cache=True,
            error=f"检查更新失败（网络错误）: {exc}",
        )

    checked_iso = datetime.fromtimestamp(now, tz=timezone.utc).isoformat()

    if resp.status_code == 404:
        new_cache = {
            "checked_at_ts": now,
            "checked_at": checked_iso,
            "latest_version": None,
            "latest_tag": None,
            "release_url": RELEASES_PAGE_URL,
            "release_notes": None,
            "published_at": None,
            "tarball_url": None,
            "tarball_name": None,
            "checksums_url": None,
            "message": "GitHub 仓库暂未发布正式 Release。",
        }
        _write_cache(cache_path, new_cache)
        return _compose_status(local_info, new_cache, ok=True, from_cache=False)

    if resp.status_code == 403:
        return _compose_status(
            local_info,
            cached,
            ok=False,
            from_cache=True,
            error="GitHub API 请求受限（速率限制），请稍后再试或直接前往 Releases 页面查看。",
        )

    if resp.status_code >= 400:
        return _compose_status(
            local_info,
            cached,
            ok=False,
            from_cache=True,
            error=f"检查更新失败（HTTP {resp.status_code}）。",
        )

    try:
        data = resp.json()
    except Exception as exc:
        return _compose_status(
            local_info,
            cached,
            ok=False,
            from_cache=True,
            error=f"解析 GitHub Release 响应失败: {exc}",
        )

    tag_name = str(data.get("tag_name") or "").strip()
    latest_version = tag_name.lstrip("vV") or None
    body = str(data.get("body") or "").strip()
    if len(body) > 4000:
        body = body[:4000] + "\n..."
    tar_url, tar_name, checksums_url = _pick_release_assets(data.get("assets"), tag_name)

    new_cache = {
        "checked_at_ts": now,
        "checked_at": checked_iso,
        "latest_version": latest_version,
        "latest_tag": tag_name or None,
        "release_url": str(data.get("html_url") or RELEASES_PAGE_URL),
        "release_notes": body or None,
        "published_at": data.get("published_at"),
        "tarball_url": tar_url,
        "tarball_name": tar_name,
        "checksums_url": checksums_url,
        "message": None,
    }
    _write_cache(cache_path, new_cache)
    return _compose_status(local_info, new_cache, ok=True, from_cache=False)


def _is_allowed_download_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if host in ALLOWED_DOWNLOAD_HOSTS:
        return True
    return host.endswith(".githubusercontent.com") or host.endswith(".github.com")


def _parse_sha256sums(text: str, target_name: str) -> str | None:
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        digest, fname = parts
        fname = fname.lstrip("* ").strip()
        if Path(fname).name == target_name and re.fullmatch(r"[0-9a-fA-F]{64}", digest):
            return digest.lower()
    return None


def _safe_extract_tar(archive_path: Path, dest_dir: Path) -> None:
    dest_resolved = dest_dir.resolve()
    with tarfile.open(archive_path, "r:gz") as tf:
        for member in tf.getmembers():
            if member.issym() or member.islnk():
                raise ValueError(f"Refusing symlink/hardlink in release archive: {member.name}")
            if not (member.isfile() or member.isdir()):
                raise ValueError(f"Refusing special file in release archive: {member.name}")
            member_path = Path(member.name)
            if member_path.is_absolute() or ".." in member_path.parts:
                raise ValueError(f"Unsafe path in release archive: {member.name}")
            target = (dest_resolved / member_path).resolve()
            try:
                target.relative_to(dest_resolved)
            except ValueError as exc:
                raise ValueError(f"Path traversal in release archive: {member.name}") from exc
        tf.extractall(dest_resolved)


def _collect_backend_rel_paths(root: Path) -> list[str]:
    rels: list[str] = []
    server_dir = root / "server"
    if server_dir.is_dir():
        for py in sorted(server_dir.glob("*.py")):
            rels.append(f"server/{py.name}")
        for mf in _SERVER_META_FILES:
            if (server_dir / mf).is_file():
                rels.append(f"server/{mf}")
    for extra in ("bin/arxiv-daily-server", "mcp_config.json"):
        if (root / extra).is_file():
            rels.append(extra)
    return rels


def _hash_paths(root: Path, rel_paths: list[str]) -> str:
    h = hashlib.sha256()
    for rel in sorted(set(rel_paths)):
        p = root / rel
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        if p.is_file():
            h.update(p.read_bytes())
        else:
            h.update(b"<missing>")
        h.update(b"\0")
    return h.hexdigest()


def _backup_managed_files(plugin_root: Path, backup_dir: Path) -> dict[str, bool]:
    """Copy managed files/dirs into backup_dir; return whether each existed."""
    existed: dict[str, bool] = {}

    def _copy_item(rel: str) -> None:
        src = plugin_root / rel
        dst = backup_dir / rel
        if not src.exists():
            existed[rel] = False
            return
        existed[rel] = True
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst, symlinks=True)
        else:
            shutil.copy2(src, dst)

    for fname in _TOP_LEVEL_FILES:
        _copy_item(fname)
    for dname in _MANAGED_DIRS:
        _copy_item(dname)
    _copy_item("ui/dist")

    server_dir = plugin_root / "server"
    if server_dir.is_dir():
        for py in server_dir.glob("*.py"):
            _copy_item(f"server/{py.name}")
        for mf in _SERVER_META_FILES:
            _copy_item(f"server/{mf}")
    return existed


def _restore_managed_files(
    plugin_root: Path,
    backup_dir: Path,
    existed: dict[str, bool],
) -> None:
    """Restore managed files/dirs from backup_dir after a failed update."""
    for rel, was_present in existed.items():
        dst = plugin_root / rel
        src = backup_dir / rel
        if dst.is_dir():
            shutil.rmtree(dst, ignore_errors=True)
        elif dst.exists():
            dst.unlink(missing_ok=True)
        if was_present and src.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dst, symlinks=True)
            else:
                shutil.copy2(src, dst)

    # Also restore any server/*.py that might have been removed during update
    backup_server = backup_dir / "server"
    if backup_server.is_dir():
        dst_server = plugin_root / "server"
        dst_server.mkdir(parents=True, exist_ok=True)
        for py in backup_server.glob("*.py"):
            shutil.copy2(py, dst_server / py.name)


def apply_plugin_update(
    plugin_root: Path,
    cache_path: Path,
    *,
    http_client: httpx.Client | None = None,
    run_uv_sync: bool = True,
) -> dict[str, Any]:
    """Download, verify, and apply the latest prebuilt GitHub Release safely."""
    local_info = get_local_plugin_info(plugin_root)
    if local_info["install_mode"] == "git":
        return {
            "ok": False,
            "error": (
                "检测到当前为 Git 源码安装，已禁止压缩包覆盖。"
                f"请在终端执行：{local_info['manual_update_cmd']}"
            ),
        }

    status = check_for_updates(plugin_root, cache_path, force=True, http_client=http_client)
    if not status.get("ok"):
        return {"ok": False, "error": status.get("error") or "检查更新失败。"}
    if not status.get("update_available"):
        return {
            "ok": True,
            "previous_version": local_info["current_version"],
            "new_version": local_info["current_version"],
            "backend_changed": False,
            "deps_changed": False,
            "restart_required": False,
            "message": f"当前已是最新版本 v{local_info['current_version']}。",
            "update_status": status,
        }

    tarball_url = str(status.get("tarball_url") or "").strip()
    tarball_name = str(status.get("tarball_name") or "arxiv-daily.tar.gz").strip()
    checksums_url = str(status.get("checksums_url") or "").strip()
    if not tarball_url:
        return {
            "ok": False,
            "error": "最新 Release 缺少预打包压缩包附件，请前往 GitHub Releases 页面手动下载。",
        }
    if not _is_allowed_download_url(tarball_url):
        return {"ok": False, "error": f"拒绝从非信任域名下载更新包：{tarball_url}"}
    if checksums_url and not _is_allowed_download_url(checksums_url):
        return {"ok": False, "error": f"拒绝从非信任域名下载校验文件：{checksums_url}"}

    headers = {"User-Agent": USER_AGENT}
    with tempfile.TemporaryDirectory() as tmp_str:
        tmp_dir = Path(tmp_str)
        archive_path = tmp_dir / tarball_name
        ctx = (
            nullcontext(http_client)
            if http_client is not None
            else httpx.Client(timeout=60.0, follow_redirects=True)
        )
        try:
            with ctx as client:
                tar_resp = client.get(tarball_url, headers=headers)
                tar_resp.raise_for_status()
                archive_bytes = tar_resp.content
                archive_path.write_bytes(archive_bytes)

                if checksums_url:
                    cs_resp = client.get(checksums_url, headers=headers)
                    cs_resp.raise_for_status()
                    expected_sha = _parse_sha256sums(cs_resp.text, tarball_name)
                    if expected_sha is None:
                        return {
                            "ok": False,
                            "error": f"SHA256SUMS.txt 中未找到 {tarball_name} 的校验记录。",
                        }
                    actual_sha = hashlib.sha256(archive_bytes).hexdigest().lower()
                    if actual_sha != expected_sha:
                        return {
                            "ok": False,
                            "error": "更新包 SHA-256 校验失败，已中止安装。",
                        }
        except Exception as exc:
            return {"ok": False, "error": f"下载更新包失败: {exc}"}

        extracted_dir = tmp_dir / "extracted"
        extracted_dir.mkdir(parents=True, exist_ok=True)
        try:
            _safe_extract_tar(archive_path, extracted_dir)
        except Exception as exc:
            return {"ok": False, "error": f"解压更新包失败: {exc}"}

        new_root = extracted_dir / "arxiv-daily"
        if not (new_root / "plugin.json").is_file() or not (new_root / "ui" / "dist" / "index.html").is_file():
            return {"ok": False, "error": "更新包结构不完整（缺少 plugin.json 或 ui/dist/index.html）。"}

        old_backend_hash = _hash_paths(plugin_root, _collect_backend_rel_paths(plugin_root))
        new_backend_hash = _hash_paths(new_root, _collect_backend_rel_paths(new_root))
        backend_changed = old_backend_hash != new_backend_hash

        deps_files = ["server/pyproject.toml", "server/uv.lock"]
        old_deps_hash = _hash_paths(plugin_root, deps_files)
        new_deps_hash = _hash_paths(new_root, deps_files)
        deps_changed = (old_deps_hash != new_deps_hash) or not (plugin_root / "server" / ".venv").exists()

        backup_dir = tmp_dir / "backup"
        backup_dir.mkdir(parents=True, exist_ok=True)
        existed = _backup_managed_files(plugin_root, backup_dir)

        try:
            for fname in _TOP_LEVEL_FILES:
                src_f = new_root / fname
                dst_f = plugin_root / fname
                if src_f.is_file():
                    shutil.copy2(src_f, dst_f)

            for dname in _MANAGED_DIRS:
                src_d = new_root / dname
                dst_d = plugin_root / dname
                if src_d.is_dir():
                    if dst_d.exists():
                        shutil.rmtree(dst_d)
                    shutil.copytree(src_d, dst_d, symlinks=True)

            dst_ui_dist = plugin_root / "ui" / "dist"
            dst_ui_dist.mkdir(parents=True, exist_ok=True)
            shutil.copy2(new_root / "ui" / "dist" / "index.html", dst_ui_dist / "index.html")

            new_server_dir = new_root / "server"
            dst_server_dir = plugin_root / "server"
            dst_server_dir.mkdir(parents=True, exist_ok=True)
            new_py_names = {p.name for p in new_server_dir.glob("*.py")}
            for existing_py in dst_server_dir.glob("*.py"):
                if existing_py.name not in new_py_names:
                    existing_py.unlink()
            for py in new_server_dir.glob("*.py"):
                shutil.copy2(py, dst_server_dir / py.name)
            for mf in _SERVER_META_FILES:
                src_mf = new_server_dir / mf
                if src_mf.is_file():
                    shutil.copy2(src_mf, dst_server_dir / mf)

            for exe_rel in ("bin/arxiv-daily-server", "scripts/build.sh", "scripts/install.sh"):
                exe_path = plugin_root / exe_rel
                if exe_path.is_file():
                    os.chmod(exe_path, 0o755)

            if deps_changed and run_uv_sync:
                uv_bin = shutil.which("uv")
                if not uv_bin:
                    raise RuntimeError("未找到 uv，无法同步更新后的 Python 依赖。")
                proc = subprocess.run(
                    [uv_bin, "sync", "--no-dev"],
                    cwd=str(dst_server_dir),
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                if proc.returncode != 0:
                    err_detail = (proc.stderr or proc.stdout or "").strip()
                    raise RuntimeError(f"uv sync --no-dev 失败: {err_detail}")
        except Exception as exc:
            _restore_managed_files(plugin_root, backup_dir, existed)
            return {"ok": False, "error": f"应用更新失败并已回滚: {exc}"}

    refreshed_status = get_cached_update_status(plugin_root, cache_path)
    new_version = refreshed_status["current_version"]
    if backend_changed:
        msg = (
            f"已更新至 v{new_version}（包含后端代码变更）。"
            "请在 Antigravity 的 MCP Servers 设置中重启 arxiv-daily_reader（或重启 Antigravity）使其生效。"
        )
    else:
        msg = f"已更新至 v{new_version}（仅界面/文档变更）。重新打开 arXiv Daily 面板即可生效，无需重启 MCP。"

    return {
        "ok": True,
        "previous_version": local_info["current_version"],
        "new_version": new_version,
        "backend_changed": backend_changed,
        "deps_changed": deps_changed,
        "restart_required": backend_changed,
        "message": msg,
        "update_status": refreshed_status,
    }
