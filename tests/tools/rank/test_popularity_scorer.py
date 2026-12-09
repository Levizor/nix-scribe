from __future__ import annotations

import gzip
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from nix_scribe.tools.rank import scorer
from nix_scribe.tools.rank.models import ModuleCandidate
from nix_scribe.tools.rank.popularity import (
    get_rank_cache_dir,
    load_arch_pkgstats,
    load_debian_popcon,
    parse_debian_popcon,
)
from nix_scribe.tools.rank.scorer import (
    compute_score,
    resolve_cross_distro,
    score_and_rank,
)


def test_get_rank_cache_dir_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    custom = tmp_path / "custom"
    monkeypatch.setenv("NIX_SCRIBE_CACHE_DIR", str(custom))
    assert get_rank_cache_dir() == custom / "rank"

    monkeypatch.delenv("NIX_SCRIBE_CACHE_DIR")
    xdg = tmp_path / "xdg"
    monkeypatch.setenv("XDG_CACHE_HOME", str(xdg))
    assert get_rank_cache_dir() == xdg / "nix-scribe" / "rank"


def test_parse_and_cache_debian_popcon(tmp_path: Path) -> None:
    raw_text = """\
#Format
#rank name inst vote old recent no-files (maintainer)
1     dpkg   100000 90000 1000 5000 0 (Dpkg)
2     cups    50000 10000 5000 1000 0 (CUPS)
3     chrony  25000 20000 1000 1000 0 (Chrony)
------------------------------------------------------------------
4     Total   99999999 0 0 0 0 (Not in sid)
"""
    parsed = parse_debian_popcon(raw_text)
    assert parsed == {"dpkg": 100.0, "cups": 50.0, "chrony": 25.0}

    calls: list[str] = []

    def fake_http(url: str) -> bytes:
        calls.append(url)
        return gzip.compress(raw_text.encode("utf-8"))

    first = load_debian_popcon(cache_dir=tmp_path, http_get=fake_http)
    assert first == parsed
    assert len(calls) == 1

    # Cache hit
    second = load_debian_popcon(cache_dir=tmp_path, http_get=fake_http)
    assert second == parsed
    assert len(calls) == 1

    # Corrupt cache recovers
    (tmp_path / "debian-popcon.json").write_text("{corrupt", encoding="utf-8")
    third = load_debian_popcon(cache_dir=tmp_path, http_get=fake_http)
    assert third == parsed
    assert len(calls) == 2

    # Force refresh
    fourth = load_debian_popcon(
        cache_dir=tmp_path, force_refresh=True, http_get=fake_http
    )
    assert fourth == parsed
    assert len(calls) == 3


def test_load_arch_pkgstats_pagination_and_cache(tmp_path: Path) -> None:
    calls: list[str] = []

    def fake_http(url: str) -> bytes:
        calls.append(url)
        if "offset=0" in url:
            return json.dumps(
                {
                    "total": 3,
                    "count": 2,
                    "packagePopularities": [
                        {"name": "bluez", "popularity": 60.5},
                        {"name": "cups", "popularity": 40.0},
                    ],
                }
            ).encode("utf-8")
        if "offset=2" in url:
            return json.dumps(
                {
                    "total": 3,
                    "count": 1,
                    "packagePopularities": [{"name": "chrony", "popularity": 12.25}],
                }
            ).encode("utf-8")
        raise AssertionError(f"Unexpected URL: {url}")

    stats = load_arch_pkgstats(cache_dir=tmp_path, http_get=fake_http, page_size=2)
    assert stats == {"bluez": 60.5, "cups": 40.0, "chrony": 12.25}
    assert len(calls) == 2

    # Cache hit
    cached = load_arch_pkgstats(cache_dir=tmp_path, http_get=fake_http, page_size=2)
    assert cached == stats
    assert len(calls) == 2


def test_resolve_cross_distro_with_leaf_fallback_and_scoring(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(scorer.pkgmap, "set_default_variant", lambda _v: None)

    fake_db: dict[str, dict[str, str]] = {
        "debian": {"cups": "cups", "nginx": "nginx"},
        "arch": {"cups": "cups", "nginx": "nginx"},
        "fedora": {"cups": "cups"},
    }

    def fake_resolve_batch(
        packages: list[str],
        from_repo: str | None = None,
        to_repo: str | None = None,
        fallback: bool = False,
    ) -> dict[str, Any]:
        assert from_repo == "nixpkgs"
        assert fallback is True
        repo_map = fake_db.get(to_repo or "", {})
        return {
            pkg: (SimpleNamespace(name=repo_map[pkg]) if pkg in repo_map else None)
            for pkg in packages
        }

    monkeypatch.setattr(scorer.pkgmap, "resolve_batch", fake_resolve_batch)

    candidates = [
        ModuleCandidate(
            prefix="services.printing",
            category="services",
            leaf_name="printing",
            package_name="cups",
            package_source="package_option",
            option_count=10,
            has_settings=False,
        ),
        ModuleCandidate(
            prefix="services.nginx",
            category="services",
            leaf_name="nginx",
            package_name="nginxStable",
            package_source="package_option",
            option_count=25,
            has_settings=True,
        ),
        ModuleCandidate(
            prefix="services.nixosOnly",
            category="services",
            leaf_name="nixosOnly",
            package_name="nixosOnly",
            package_source="leaf_name",
            option_count=3,
            has_settings=False,
        ),
    ]

    mapping = resolve_cross_distro(candidates)
    assert mapping["services.printing"] == {
        "debian": "cups",
        "arch": "cups",
        "fedora": "cups",
    }
    # nginxStable failed, fell back to leaf_name "nginx"
    assert mapping["services.nginx"] == {
        "debian": "nginx",
        "arch": "nginx",
        "fedora": None,
    }
    assert mapping["services.nixosOnly"] == {
        "debian": None,
        "arch": None,
        "fedora": None,
    }

    ranked = score_and_rank(
        candidates,
        distro_mapping=mapping,
        debian_popcon={"cups": 50.0, "nginx": 20.0},
        arch_pkgstats={"cups": 40.0, "nginx": 10.0},
        min_distros=1,
    )
    assert [m.prefix for m in ranked] == ["services.printing", "services.nginx"]
    assert ranked[0].score == compute_score(
        debian_pop=50.0, arch_pop=40.0, distro_count=3
    )
    assert ranked[0].distro_count == 3
    assert ranked[1].distro_count == 2
