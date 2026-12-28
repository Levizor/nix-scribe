from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.environment.variables import variables

UBUNTU_DEFAULT_ENVIRONMENT = """\
PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/usr/games:/usr/local/games:/snap/bin"
"""

ARCH_DEFAULT_ENVIRONMENT = """\
#
# This file is parsed by pam_env module
#
# Syntax: simple "KEY=VAL" pairs on separate lines
#
"""


def test_environment_variables_empty_root(tmp_path: Path) -> None:
    assert variables.scan(SystemContext(tmp_path)) is None


def test_environment_variables_distro_defaults_return_none(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir()

    (etc / "environment").write_text(UBUNTU_DEFAULT_ENVIRONMENT, encoding="utf-8")
    assert variables.scan(SystemContext(tmp_path)) is None

    (etc / "environment").write_text(ARCH_DEFAULT_ENVIRONMENT, encoding="utf-8")
    assert variables.scan(SystemContext(tmp_path)) is None

    (etc / "environment").write_text("", encoding="utf-8")
    assert variables.scan(SystemContext(tmp_path)) is None


def test_environment_variables_filters_non_user_vars(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "environment").write_text(
        """\
PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/snap/bin"
LANG=en_US.UTF-8
LANGUAGE=en_US:en
LC_ALL=en_US.UTF-8
LC_TIME=de_DE.UTF-8
LOCALE_ARCHIVE=/usr/lib/locale/locale-archive
TZ=Europe/Berlin
TZDIR=/usr/share/zoneinfo
LD_LIBRARY_PATH=/usr/local/lib
XDG_DATA_DIRS=/usr/local/share:/usr/share
XDG_CONFIG_DIRS=/etc/xdg
XDG_RUNTIME_DIR=/run/user/1000
XDG_SESSION_TYPE=wayland
DISPLAY=:0
WAYLAND_DISPLAY=wayland-0
HOME=/home/alice
USER=alice
NIX_PATH=nixpkgs=/nix/var/nix/profiles/per-user/root/channels/nixos
EDITOR=nvim
MOZ_ENABLE_WAYLAND=1
XDG_CONFIG_HOME="$HOME/.config"
GTK_MODULES=${GTK_MODULES:+$GTK_MODULES:}gail:atk-bridge
http_proxy=http://proxy.internal:8080
""",
        encoding="utf-8",
    )

    mod = variables.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.variables == {
        "EDITOR": "nvim",
        "MOZ_ENABLE_WAYLAND": "1",
        "XDG_CONFIG_HOME": "$HOME/.config",
        "http_proxy": "http://proxy.internal:8080",
    }
    assert mod.resolve_claims() == set()

    cfg = emit_config(mod, source="environment.variables", prefix=mod.prefix)
    assert cfg.get(("environment", "variables", "EDITOR")).value == "nvim"
    assert cfg.get(("environment", "variables", "MOZ_ENABLE_WAYLAND")).value == "1"
    assert (
        cfg.get(("environment", "variables", "XDG_CONFIG_HOME")).value
        == "$HOME/.config"
    )
    assert (
        cfg.get(("environment", "variables", "http_proxy")).value
        == "http://proxy.internal:8080"
    )
    assert cfg.get(("environment", "variables", "PATH")) is None
    assert cfg.get(("environment", "variables", "LANG")) is None


def test_environment_variables_dropin_precedence_and_filtering(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    env_d = etc / "environment.d"
    env_d.mkdir(parents=True)

    (etc / "environment").write_text(
        """\
PATH="/usr/local/bin:/usr/bin"
EDITOR=vim
PAGER=less
CLEAR_ME=initial
""",
        encoding="utf-8",
    )
    (env_d / "10-desktop.conf").write_text(
        """\
QT_QPA_PLATFORM=wayland
EDITOR=hx
""",
        encoding="utf-8",
    )
    (env_d / "20-override.conf").write_text(
        """\
EDITOR=nvim
CLEAR_ME=
""",
        encoding="utf-8",
    )
    (env_d / "30-ignored.conf.bak").write_text("SHOULD_NOT_LOAD=1\n", encoding="utf-8")
    (env_d / "README").write_text("ALSO_IGNORED=1\n", encoding="utf-8")
    (env_d / "subdir.conf").mkdir()
    (env_d / "99-masked.conf").symlink_to("/dev/null")

    vendor_d = tmp_path / "usr" / "lib" / "environment.d"
    vendor_d.mkdir(parents=True)
    (vendor_d / "10-vendor.conf").write_text("VENDOR_VAR=1\n", encoding="utf-8")

    run_d = tmp_path / "run" / "environment.d"
    run_d.mkdir(parents=True)
    (run_d / "10-runtime.conf").write_text("RUNTIME_VAR=1\n", encoding="utf-8")

    mod = variables.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.variables == {
        "EDITOR": "nvim",
        "PAGER": "less",
        "QT_QPA_PLATFORM": "wayland",
    }


def test_environment_variables_preserves_non_string_looking_values(
    tmp_path: Path,
) -> None:
    env_d = tmp_path / "etc" / "environment.d"
    env_d.mkdir(parents=True)
    (env_d / "10-types.conf").write_text(
        """\
DEBUG=true
DRY_RUN=false
SCALE=1.5
LEADING_ZERO=01
COUNT=42
""",
        encoding="utf-8",
    )

    mod = variables.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.variables == {
        "DEBUG": "true",
        "DRY_RUN": "false",
        "SCALE": "1.5",
        "LEADING_ZERO": "01",
        "COUNT": "42",
    }
    assert all(isinstance(v, str) for v in mod.variables.values())


@pytest.mark.nix_eval
def test_environment_variables_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    etc = tmp_path / "etc"
    env_d = etc / "environment.d"
    env_d.mkdir(parents=True)

    (etc / "environment").write_text(
        UBUNTU_DEFAULT_ENVIRONMENT + "EDITOR=nvim\nLANG=en_US.UTF-8\n",
        encoding="utf-8",
    )
    (env_d / "10-user.conf").write_text(
        """\
MOZ_ENABLE_WAYLAND=1
DEBUG=true
SCALE=1.5
XDG_CONFIG_HOME=$HOME/.config
FALLBACK=${MY_BASE:-/opt/default}
""",
        encoding="utf-8",
    )

    mod = variables.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
