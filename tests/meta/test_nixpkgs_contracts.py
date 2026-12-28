import inspect
import json
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from nix_scribe_tools.introspection import discover_contracts, inspect_contract
from nix_scribe_tools.nixpkgs_data import (
    DEFAULT_CHANNEL,
    NixpkgsOptionsIndex,
    NixpkgsPackagesIndex,
    extract_option_default,
    normalize_nix_package_set,
)

from nix_scribe.export.ir import _values_equal
from nix_scribe.lib.nix_module import NixModule


def _resolve_target_contracts() -> list[type[NixModule]]:
    """Resolves contracts lazily, limiting imports to requested files when specified."""
    raw_filter = os.environ.get("NIX_SCRIBE_META_MODULES", "").strip()
    if not raw_filter:
        return discover_contracts()

    tokens = [t for t in re.split(r"[\s,]+", raw_filter) if t]
    file_tokens = [t for t in tokens if t.endswith(".py") or Path(t).is_file()]
    name_tokens = [t for t in tokens if t not in file_tokens]

    contracts: list[type[NixModule]] = []
    if file_tokens:
        contracts.extend(discover_contracts(paths=file_tokens))
    if name_tokens:
        target_names = set(name_tokens)
        contracts.extend(
            cls
            for cls in discover_contracts()
            if (cls.prefix or cls.__name__) in target_names
            or cls.__module__ in target_names
        )

    return list(dict.fromkeys(contracts))


def _channel_settings() -> tuple[str, bool]:
    channel = os.environ.get("NIX_SCRIBE_NIXPKGS_CHANNEL", DEFAULT_CHANNEL)
    force_refresh = os.environ.get("NIX_SCRIBE_FORCE_REFRESH") == "1"
    return channel, force_refresh


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    if "contract_cls" not in metafunc.fixturenames:
        return
    if "not meta" in (metafunc.config.option.markexpr or ""):
        metafunc.parametrize("contract_cls", [])
        return

    contracts = _resolve_target_contracts()
    metafunc.parametrize(
        "contract_cls",
        contracts,
        ids=[cls.prefix or cls.__name__ for cls in contracts],
    )


@pytest.fixture(scope="session")
def options_index() -> NixpkgsOptionsIndex:
    channel, force_refresh = _channel_settings()
    return NixpkgsOptionsIndex.from_channel(channel, force_refresh=force_refresh)


@pytest.fixture(scope="session")
def packages_index() -> NixpkgsPackagesIndex:
    channel, force_refresh = _channel_settings()
    return NixpkgsPackagesIndex.from_channel(channel, force_refresh=force_refresh)


def _contract_source_file(contract_cls: type[NixModule]) -> str:
    source = inspect.getsourcefile(contract_cls)
    if not source:
        return contract_cls.__module__
    path = Path(source).resolve()
    cwd = Path.cwd().resolve()
    try:
        return path.relative_to(cwd).as_posix()
    except ValueError:
        return path.as_posix()


@dataclass
class _MetaReportCollector:
    channel: str
    report_path: Path | None
    passed: list[str] = field(default_factory=list)
    failed: list[dict[str, Any]] = field(default_factory=list)

    def write(self) -> None:
        if self.report_path is None:
            return
        self.report_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "channel": self.channel,
            "passed": sorted(set(self.passed)),
            "failed": sorted(self.failed, key=lambda item: item["contract_id"]),
        }
        self.report_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )


@pytest.fixture(scope="session")
def meta_report() -> Iterator[_MetaReportCollector]:
    channel, _ = _channel_settings()
    raw_path = os.environ.get("NIX_SCRIBE_META_REPORT", "").strip()
    report_path = Path(raw_path) if raw_path else None
    collector = _MetaReportCollector(channel=channel, report_path=report_path)
    yield collector
    collector.write()


@pytest.mark.meta
def test_contract_against_nixpkgs(
    contract_cls: type[NixModule],
    options_index: NixpkgsOptionsIndex,
    packages_index: NixpkgsPackagesIndex,
    meta_report: _MetaReportCollector,
) -> None:
    spec = inspect_contract(contract_cls)
    contract_id = contract_cls.prefix or contract_cls.__name__

    missing_options = [
        opt for opt in spec.option_paths if not options_index.has_option(opt)
    ]
    missing_packages = [
        pkg
        for pkg in sorted(spec.package_claims)
        if not packages_index.has_package(pkg)
    ]
    versioned_packages = [
        f"{pkg} -> {normalize_nix_package_set(pkg)}"
        for pkg in sorted(spec.package_claims)
        if normalize_nix_package_set(pkg) != pkg
    ]

    default_mismatches: list[str] = []
    for opt_path, declared_default in spec.option_defaults.items():
        meta = options_index.get(opt_path)
        if meta is None:
            continue
        upstream_def = extract_option_default(meta)
        if upstream_def is not None and not _values_equal(
            declared_default, upstream_def
        ):
            default_mismatches.append(
                f"{opt_path}: contract declares {declared_default!r}, "
                f"nixpkgs default is {upstream_def!r}"
            )

    errors: list[str] = []
    if missing_options:
        errors.append(f"options not found in nixpkgs: {missing_options}")
    if missing_packages:
        errors.append(f"claimed packages not found in nixpkgs: {missing_packages}")
    if versioned_packages:
        errors.append(
            "claimed packages use versioned interpreter sets (use unversioned aliases): "
            f"{versioned_packages}"
        )
    if default_mismatches:
        errors.append(f"nix_default mismatches against nixpkgs: {default_mismatches}")

    if errors:
        meta_report.failed.append(
            {
                "contract_id": contract_id,
                "class_name": contract_cls.__name__,
                "source_file": _contract_source_file(contract_cls),
                "missing_options": missing_options,
                "missing_packages": missing_packages,
                "default_mismatches": default_mismatches,
            }
        )
    else:
        meta_report.passed.append(contract_id)

    assert not errors, f"[{contract_cls.__name__}] " + "; ".join(errors)
