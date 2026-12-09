from __future__ import annotations

import json
import re
import shutil
import subprocess

from nix_scribe.tools.rank.models import RankedModule

MODULE_ISSUE_LABEL = "module"
_MODULE_TITLE_RE = re.compile(r"^\s*\[Module\]\s*:\s*([A-Za-z0-9_.-]+)", re.IGNORECASE)


def _find_gh() -> str:
    gh_bin = shutil.which("gh")
    if gh_bin is None:
        raise RuntimeError("'gh' CLI was not found in PATH")
    return gh_bin


def parse_module_issue_prefix(title: str) -> str | None:
    """Extracts a NixOS option prefix from a `[Module]: <prefix>` issue title."""
    match = _MODULE_TITLE_RE.match(title)
    return match.group(1) if match else None


def fetch_open_module_issue_prefixes(*, repo: str | None = None) -> set[str]:
    """Fetches open `[Module]:` GitHub issues via `gh` and returns their prefixes."""
    gh_bin = _find_gh()
    cmd = [
        gh_bin,
        "issue",
        "list",
        "--label",
        MODULE_ISSUE_LABEL,
        "--state",
        "open",
        "--limit",
        "500",
        "--json",
        "title",
    ]
    if repo:
        cmd.extend(["--repo", repo])

    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        err = proc.stderr.strip() or proc.stdout.strip()
        raise RuntimeError(f"Failed to list GitHub module issues: {err}")

    items = json.loads(proc.stdout or "[]")
    prefixes: set[str] = set()
    for item in items:
        title = item.get("title")
        if isinstance(title, str):
            prefix = parse_module_issue_prefix(title)
            if prefix:
                prefixes.add(prefix)
    return prefixes


def format_module_issue_title(mod: RankedModule) -> str:
    return f"[Module]: {mod.prefix}"


def format_module_issue_body(mod: RankedModule) -> str:
    """Formats a GitHub issue body matching `.github/ISSUE_TEMPLATE/module_request.yml`."""
    options_lines = [f"- `{mod.prefix}.enable = true;`"]
    if mod.has_settings:
        options_lines.append(f"- `{mod.prefix}.settings.*`")
    options_block = "\n".join(options_lines)

    distros_summary = (
        f"Debian: `{mod.debian_package or 'n/a'}`, "
        f"Arch: `{mod.arch_package or 'n/a'}`, "
        f"Fedora: `{mod.fedora_package or 'n/a'}`"
    )

    return (
        f"### Target Component\n\n"
        f"{mod.prefix}\n\n"
        f"### Source Configuration & Files\n\n"
        f"- Run `nix-scribe-probe {mod.package_name}` to inspect `/etc/**`, "
        f"systemd units, and binaries across Ubuntu, Fedora, and Arch.\n\n"
        f"### Target NixOS Options\n\n"
        f"{options_block}\n\n"
        f"### Additional Notes\n\n"
        f"- **Inferred nixpkgs package**: `{mod.package_name}` ({mod.package_source})\n"
        f"- **Cross-distro packages**: {distros_summary}\n"
        f"- **NixOS option count**: {mod.option_count} "
        f"(has `settings`: {'yes' if mod.has_settings else 'no'})\n"
        f"- **Popularity signals**: Debian popcon {mod.debian_popularity:.1f}%, "
        f"Arch pkgstats {mod.arch_popularity:.1f}% (combined score: {mod.score:.2f})\n"
    )


def create_module_issue(
    mod: RankedModule,
    *,
    repo: str | None = None,
    dry_run: bool = False,
) -> str:
    """Creates a GitHub issue for a ranked module candidate via `gh issue create`."""
    title = format_module_issue_title(mod)
    body = format_module_issue_body(mod)
    if dry_run:
        return f"[dry-run] {title}"

    gh_bin = _find_gh()
    cmd = [
        gh_bin,
        "issue",
        "create",
        "--title",
        title,
        "--body",
        body,
        "--label",
        MODULE_ISSUE_LABEL,
    ]
    if repo:
        cmd.extend(["--repo", repo])

    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        err = proc.stderr.strip() or proc.stdout.strip()
        raise RuntimeError(f"Failed to create GitHub issue for {mod.prefix}: {err}")
    return proc.stdout.strip()
