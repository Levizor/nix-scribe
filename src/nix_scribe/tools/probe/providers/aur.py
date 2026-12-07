from __future__ import annotations

import io
import json
import os
import re
import tarfile
import urllib.parse

from nix_scribe.tools.probe.archives import normalize_archive_path, strip_tar_prefix
from nix_scribe.tools.probe.models import ArchiveContents
from nix_scribe.tools.probe.providers.base import DistroProvider, ProbeContext

AUR_BASE = "https://aur.archlinux.org"
AUR_RPC_INFO_BASE = f"{AUR_BASE}/rpc/v5/info/"

SYSTEMD_UNIT_SUFFIXES: tuple[str, ...] = (
    ".service",
    ".socket",
    ".timer",
    ".target",
    ".path",
    ".mount",
    ".slice",
)

_PKGDIR_PATH_RE = re.compile(r"""\$\{?pkgdir\}?(/[A-Za-z0-9._+/@${}-]+)""")
_PKGBUILD_VAR_RE = re.compile(
    r"""^\s*([A-Za-z_][A-Za-z0-9_]*)=['"]?([A-Za-z0-9._+/@-]+)['"]?\s*$"""
)


def _parse_srcinfo(
    srcinfo_text: str,
) -> tuple[list[str], list[str], str | None, dict[str, str]]:
    backups: list[str] = []
    depends: list[str] = []
    seen_deps: set[str] = set()
    install_file: str | None = None
    variables: dict[str, str] = {}

    for raw_line in srcinfo_text.splitlines():
        line = raw_line.strip()
        if "=" not in line:
            continue
        key, val = (part.strip() for part in line.split("=", 1))
        if key == "backup" and val:
            backups.append(normalize_archive_path(val))
        elif key == "depends" and val:
            pkg_name = re.split(r"[<>=:]", val, maxsplit=1)[0].strip()
            if pkg_name and pkg_name not in seen_deps:
                seen_deps.add(pkg_name)
                depends.append(pkg_name)
        elif key == "install" and val:
            install_file = val
        elif key in ("pkgname", "pkgbase", "pkgver", "pkgrel") and val:
            variables.setdefault(key, val)

    return backups, depends, install_file, variables


def _collect_pkgbuild_vars(
    pkgbuild_text: str, base_vars: dict[str, str]
) -> dict[str, str]:
    variables = dict(base_vars)
    for line in pkgbuild_text.splitlines():
        match = _PKGBUILD_VAR_RE.match(line)
        if match:
            variables[match.group(1)] = match.group(2)
    return variables


def _expand_shell_vars(text: str, variables: dict[str, str]) -> str:
    def _replace(match: re.Match[str]) -> str:
        name = match.group(1) or match.group(2)
        return variables.get(name, match.group(0))

    return re.sub(
        r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)",
        _replace,
        text,
    )


def _extract_pkgdir_paths(
    pkgbuild_text: str, variables: dict[str, str] | None = None
) -> list[str]:
    resolved_vars = _collect_pkgbuild_vars(pkgbuild_text, variables or {})
    paths: list[str] = []
    seen: set[str] = set()
    for line in pkgbuild_text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        for match in _PKGDIR_PATH_RE.findall(line):
            expanded = _expand_shell_vars(match, resolved_vars)
            cleaned = expanded.rstrip(".,;:)'\"`")
            if "$" in cleaned or "*" in cleaned or "{" in cleaned or "}" in cleaned:
                continue
            path = normalize_archive_path(cleaned)
            if path != "/" and path not in seen:
                seen.add(path)
                paths.append(path)
    return paths


def parse_aur_snapshot(tar_gz_bytes: bytes) -> ArchiveContents:
    """Parses an AUR snapshot .tar.gz recipe without executing PKGBUILD."""
    contents = ArchiveContents(source_type="recipe")
    snapshot_files: dict[str, bytes] = {}

    with tarfile.open(fileobj=io.BytesIO(tar_gz_bytes), mode="r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            cleaned = strip_tar_prefix(member.name)
            parts = cleaned.split("/", 1)
            rel_name = parts[1] if len(parts) == 2 else parts[0]
            extracted = tf.extractfile(member)
            if extracted is not None:
                snapshot_files[rel_name] = extracted.read()

    install_filename: str | None = None
    srcinfo_vars: dict[str, str] = {}
    if ".SRCINFO" in snapshot_files:
        srcinfo_text = snapshot_files[".SRCINFO"].decode("utf-8", errors="replace")
        backups, depends, install_filename, srcinfo_vars = _parse_srcinfo(srcinfo_text)
        contents.declared_paths.extend(backups)
        contents.depends = depends

    if "PKGBUILD" in snapshot_files:
        pkgbuild_text = snapshot_files["PKGBUILD"].decode("utf-8", errors="replace")
        contents.recipe_text = pkgbuild_text
        for path in _extract_pkgdir_paths(pkgbuild_text, srcinfo_vars):
            if path not in contents.declared_paths:
                contents.declared_paths.append(path)

    if install_filename and install_filename in snapshot_files:
        contents.install_script = snapshot_files[install_filename].decode(
            "utf-8", errors="replace"
        )
    else:
        for rel_name in sorted(snapshot_files):
            if rel_name.endswith(".install"):
                contents.install_script = snapshot_files[rel_name].decode(
                    "utf-8", errors="replace"
                )
                break

    declared_etc_by_base = {
        os.path.basename(p): p for p in contents.declared_paths if p.startswith("/etc/")
    }
    for rel_name, raw_bytes in snapshot_files.items():
        base = os.path.basename(rel_name)
        if base.endswith(SYSTEMD_UNIT_SUFFIXES):
            contents.files[f"/usr/lib/systemd/system/{base}"] = raw_bytes
        elif base in declared_etc_by_base:
            contents.files[declared_etc_by_base[base]] = raw_bytes

    return contents


class AurProvider(DistroProvider):
    """Fetches and inspects AUR source recipes (PKGBUILD, .SRCINFO, bundled units/install)."""

    name = "aur"
    pkgmap_repo = "aur"
    default_enabled = False

    def fetch_and_parse(
        self,
        package: str,
        ctx: ProbeContext,
    ) -> tuple[str | None, ArchiveContents]:
        info_url = f"{AUR_RPC_INFO_BASE}{urllib.parse.quote(package, safe='')}"
        raw_info = ctx.fetch_bytes(info_url, f"AUR metadata for {package}")
        payload = json.loads(raw_info.decode("utf-8"))
        results = payload.get("results", [])
        chosen = next((r for r in results if r.get("Name") == package), None)
        if chosen is None:
            raise LookupError(f"Package '{package}' not found in AUR")

        url_path = chosen.get("URLPath")
        if not url_path:
            raise LookupError(f"AUR package '{package}' has no snapshot URL")

        snapshot_url = f"{AUR_BASE}{url_path}"
        tar_gz = ctx.fetch_bytes(snapshot_url, f"AUR snapshot {package}")
        ctx.progress.set_status(f"Parsing AUR {package} recipe...")
        contents = parse_aur_snapshot(tar_gz)
        if not contents.depends and isinstance(chosen.get("Depends"), list):
            contents.depends = [
                re.split(r"[<>=:]", str(dep), maxsplit=1)[0].strip()
                for dep in chosen["Depends"]
                if str(dep).strip()
            ]
        version = str(chosen.get("Version") or "") or None
        return version, contents
