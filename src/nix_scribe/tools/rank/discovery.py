from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from nix_scribe.lib.introspection import discover_contracts, inspect_contract
from nix_scribe.tools.rank.models import DEFAULT_CATEGORIES, ModuleCandidate

_PKGS_ATTR_RE = re.compile(r"\bpkgs\.([A-Za-z0-9_+-]+(?:\.[A-Za-z0-9_+-]+)*)")
_NIX_METHOD_SEGMENTS: frozenset[str] = frozenset(
    {
        "override",
        "overrideAttrs",
        "overrideScope",
        "withPackages",
        "out",
        "bin",
        "dev",
        "lib",
    }
)


def _extract_literal_text(val: Any) -> str | None:
    if isinstance(val, str):
        return val
    if isinstance(val, dict):
        text = val.get("text")
        if isinstance(text, str):
            return text
    return None


def extract_package_name(package_option_meta: dict[str, Any] | None) -> str | None:
    """Extracts a Nixpkgs attribute name from a `<prefix>.package` option entry."""
    if not package_option_meta:
        return None
    for key in ("default", "defaultText"):
        text = _extract_literal_text(package_option_meta.get(key))
        if not text:
            continue
        match = _PKGS_ATTR_RE.search(text)
        if match:
            segments = match.group(1).split(".")
            while len(segments) > 1 and segments[-1] in _NIX_METHOD_SEGMENTS:
                segments.pop()
            if segments and segments[-1] not in _NIX_METHOD_SEGMENTS:
                return segments[-1]
    return None


def get_implemented_prefixes(
    package_name: str = "nix_scribe.modules.nixos",
) -> set[str]:
    """Returns NixOS option prefixes already implemented by built-in NixModule contracts."""
    implemented: set[str] = set()
    for contract_cls in discover_contracts(package_name):
        spec = inspect_contract(contract_cls)
        if spec.prefix:
            implemented.add(spec.prefix)
        for opt_path in spec.option_paths:
            if opt_path.endswith(".enable"):
                implemented.add(opt_path.removesuffix(".enable"))
    return implemented


def enumerate_candidates(
    options: dict[str, dict[str, Any]],
    *,
    categories: Sequence[str] = DEFAULT_CATEGORIES,
    excluded_prefixes: set[str] | None = None,
    max_depth: int = 2,
) -> list[ModuleCandidate]:
    """Discovers unimplemented `<prefix>.enable` NixOS module candidates from options.json."""
    allowed_categories = set(categories)
    excluded = excluded_prefixes or set()

    candidate_prefixes: list[str] = []
    for opt_path, meta in options.items():
        if not opt_path.endswith(".enable"):
            continue
        if "<name>" in opt_path or "*" in opt_path or ".settings." in opt_path:
            continue
        if meta.get("internal") or meta.get("readOnly"):
            continue

        prefix = opt_path.removesuffix(".enable")
        parts = prefix.split(".")
        if (
            len(parts) < 2
            or len(parts) > max_depth
            or parts[0] not in allowed_categories
        ):
            continue
        if prefix in excluded:
            continue
        candidate_prefixes.append(prefix)

    candidate_prefixes.sort()
    candidate_set = set(candidate_prefixes)

    option_counts: dict[str, int] = dict.fromkeys(candidate_prefixes, 0)
    has_settings_map: dict[str, bool] = dict.fromkeys(candidate_prefixes, False)

    for opt_path in options:
        parts = opt_path.split(".")
        if not parts or parts[0] not in allowed_categories:
            continue
        for idx in range(2, len(parts)):
            maybe_prefix = ".".join(parts[:idx])
            if maybe_prefix in candidate_set:
                option_counts[maybe_prefix] += 1
                if parts[idx] == "settings":
                    has_settings_map[maybe_prefix] = True

    candidates: list[ModuleCandidate] = []
    for prefix in candidate_prefixes:
        category = prefix.split(".", 1)[0]
        leaf_name = prefix.rsplit(".", 1)[-1]
        inferred_pkg = extract_package_name(options.get(f"{prefix}.package"))
        if inferred_pkg:
            pkg_name = inferred_pkg
            pkg_source = "package_option"
        else:
            pkg_name = leaf_name
            pkg_source = "leaf_name"

        candidates.append(
            ModuleCandidate(
                prefix=prefix,
                category=category,
                leaf_name=leaf_name,
                package_name=pkg_name,
                package_source=pkg_source,
                option_count=option_counts[prefix],
                has_settings=has_settings_map[prefix],
            )
        )

    return candidates
