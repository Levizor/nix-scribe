from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export import SystemConfiguration
from nix_scribe.export.defaults import DefaultsMode, filter_defaults
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.flatpak import flatpak
from nix_scribe.scanners.services.fstrim import fstrim
from nix_scribe.scanners.services.gvfs import gvfs
from nix_scribe.scanners.services.power_profiles_daemon import power_profiles_daemon
from nix_scribe.scanners.xdg.portal import portal
from nix_scribe.tools.eval import NixEvalResult

VENDOR_FSTRIM_TIMER = """\
[Unit]
Description=Discard unused filesystem blocks once a week
Documentation=man:fstrim

[Timer]
OnCalendar=weekly
AccuracySec=1h
Persistent=true
RandomizedDelaySec=100min

[Install]
WantedBy=timers.target
"""


def _write_unit(
    tmp_path: Path,
    unit_name: str,
    content: str | None = None,
    *,
    lib_dir: str = "usr/lib/systemd/system",
) -> None:
    unit_dir = tmp_path / lib_dir
    unit_dir.mkdir(parents=True, exist_ok=True)
    text = content if content is not None else f"[Unit]\nDescription={unit_name}\n"
    (unit_dir / unit_name).write_text(text, encoding="utf-8")


def _enable_unit(
    tmp_path: Path,
    unit_name: str,
    *,
    target: str = "multi-user.target",
    lib_dir: str = "usr/lib/systemd/system",
    content: str | None = None,
) -> None:
    _write_unit(tmp_path, unit_name, content=content, lib_dir=lib_dir)
    wants_dir = tmp_path / "etc/systemd/system" / f"{target}.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit_name).symlink_to(f"/{lib_dir}/{unit_name}")


def _mask_unit(
    tmp_path: Path,
    unit_name: str,
    *,
    etc_dir: str = "etc/systemd/system",
) -> None:
    target_dir = tmp_path / etc_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / unit_name).symlink_to("/dev/null")


def test_desktop_glue_scanners_are_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.fstrim" in scanners
    assert "services.power-profiles-daemon" in scanners
    assert "services.flatpak" in scanners
    assert "services.gvfs" in scanners


def test_fstrim_empty_and_disabled(tmp_path: Path) -> None:
    assert fstrim.scan(SystemContext(tmp_path)) is None

    _write_unit(tmp_path, "fstrim.timer", content=VENDOR_FSTRIM_TIMER)
    assert fstrim.scan(SystemContext(tmp_path)) is None


def test_fstrim_masked_emits_enable_false(tmp_path: Path) -> None:
    _write_unit(tmp_path, "fstrim.timer", content=VENDOR_FSTRIM_TIMER)
    _mask_unit(tmp_path, "fstrim.timer")

    mod = fstrim.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is False
    assert mod.interval is None
    assert mod.resolve_claims() == set()

    cfg = emit_config(mod, source="services.fstrim", prefix=mod.prefix)
    assert cfg.get(("services", "fstrim", "enable")).value is False
    assert cfg.get(("services", "fstrim", "interval")) is None


def test_fstrim_enabled_with_default_weekly_interval(tmp_path: Path) -> None:
    _enable_unit(
        tmp_path,
        "fstrim.timer",
        target="timers.target",
        content=VENDOR_FSTRIM_TIMER,
    )

    mod = fstrim.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.interval == "weekly"
    assert mod.resolve_claims() == set()

    cfg = emit_config(mod, source="services.fstrim", prefix=mod.prefix)
    filtered, matched = filter_defaults(cfg, mode=DefaultsMode.KEEP_ENABLE)
    assert filtered.get(("services", "fstrim", "enable")).value is True
    assert filtered.get(("services", "fstrim", "interval")) is None
    assert [record.path for record in matched] == [("services", "fstrim", "interval")]


def test_fstrim_dropin_reset_and_calendar_with_colons(tmp_path: Path) -> None:
    _enable_unit(
        tmp_path,
        "fstrim.timer",
        target="timers.target",
        content=VENDOR_FSTRIM_TIMER,
    )
    dropin_dir = tmp_path / "etc/systemd/system/fstrim.timer.d"
    dropin_dir.mkdir(parents=True)
    (dropin_dir / "override.conf").write_text(
        "[Timer]\nOnCalendar=\nOnCalendar=Mon *-*-* 02:00:00\n",
        encoding="utf-8",
    )

    mod = fstrim.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.interval == "Mon *-*-* 02:00:00"

    cfg = emit_config(mod, source="services.fstrim", prefix=mod.prefix)
    assert cfg.get(("services", "fstrim", "interval")).value == "Mon *-*-* 02:00:00"


def test_fstrim_etc_unit_shadows_vendor_unit(tmp_path: Path) -> None:
    _enable_unit(
        tmp_path,
        "fstrim.timer",
        target="timers.target",
        content=VENDOR_FSTRIM_TIMER,
    )
    _write_unit(
        tmp_path,
        "fstrim.timer",
        lib_dir="etc/systemd/system",
        content="[Timer]\nOnCalendar=daily\n",
    )

    mod = fstrim.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.interval == "daily"


def test_fstrim_dropin_clearing_oncalendar_omits_interval(tmp_path: Path) -> None:
    _enable_unit(
        tmp_path,
        "fstrim.timer",
        target="timers.target",
        content=VENDOR_FSTRIM_TIMER,
    )
    dropin_dir = tmp_path / "etc/systemd/system/fstrim.timer.d"
    dropin_dir.mkdir(parents=True)
    (dropin_dir / "clear.conf").write_text("[Timer]\nOnCalendar=\n", encoding="utf-8")

    mod = fstrim.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.interval is None


def test_power_profiles_daemon_empty_and_static_unit(tmp_path: Path) -> None:
    assert power_profiles_daemon.scan(SystemContext(tmp_path)) is None

    _write_unit(tmp_path, "power-profiles-daemon.service")
    mod = power_profiles_daemon.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"power-profiles-daemon"}

    cfg = emit_config(mod, source="services.power-profiles-daemon", prefix=mod.prefix)
    assert cfg.get(("services", "power-profiles-daemon", "enable")).value is True


def test_power_profiles_daemon_enabled_and_masked(tmp_path: Path) -> None:
    _enable_unit(
        tmp_path,
        "power-profiles-daemon.service",
        target="graphical.target",
    )
    assert power_profiles_daemon.scan(SystemContext(tmp_path)) is not None

    _mask_unit(tmp_path, "power-profiles-daemon.service")
    assert power_profiles_daemon.scan(SystemContext(tmp_path)) is None


@pytest.mark.parametrize(
    "conflicting_unit",
    ["tlp.service", "tlp-pd.service", "auto-cpufreq.service"],
)
def test_power_profiles_daemon_yields_when_conflicting_service_enabled(
    tmp_path: Path,
    conflicting_unit: str,
) -> None:
    _write_unit(tmp_path, "power-profiles-daemon.service")
    _enable_unit(tmp_path, conflicting_unit)

    assert power_profiles_daemon.scan(SystemContext(tmp_path)) is None


def test_power_profiles_daemon_ignores_disabled_tlp_unit(tmp_path: Path) -> None:
    _write_unit(tmp_path, "power-profiles-daemon.service")
    _write_unit(tmp_path, "tlp.service")

    mod = power_profiles_daemon.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True


def test_flatpak_empty_binary_and_state_dir(tmp_path: Path) -> None:
    assert flatpak.scan(SystemContext(tmp_path)) is None

    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "flatpak").touch()

    mod = flatpak.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"flatpak"}

    cfg = emit_config(mod, source="services.flatpak", prefix=mod.prefix)
    assert cfg.get(("services", "flatpak", "enable")).value is True


def test_flatpak_detected_via_var_lib_dir(tmp_path: Path) -> None:
    (tmp_path / "var/lib/flatpak").mkdir(parents=True)

    mod = flatpak.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"flatpak"}


def test_gvfs_empty_and_user_unit(tmp_path: Path) -> None:
    assert gvfs.scan(SystemContext(tmp_path)) is None

    _write_unit(tmp_path, "gvfs-daemon.service", lib_dir="usr/lib/systemd/user")
    mod = gvfs.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"gvfs"}

    cfg = emit_config(mod, source="services.gvfs", prefix=mod.prefix)
    assert cfg.get(("services", "gvfs", "enable")).value is True


@pytest.mark.parametrize(
    "marker_path",
    [
        "usr/libexec/gvfsd",
        "usr/lib/gvfs/gvfsd",
        "usr/share/dbus-1/services/org.gtk.vfs.Daemon.service",
    ],
)
def test_gvfs_detected_via_distro_markers(tmp_path: Path, marker_path: str) -> None:
    marker = tmp_path / marker_path
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("", encoding="utf-8")

    mod = gvfs.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"gvfs"}


def test_gvfs_masked_user_unit_returns_none(tmp_path: Path) -> None:
    marker = tmp_path / "usr/libexec/gvfsd"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("", encoding="utf-8")
    _mask_unit(tmp_path, "gvfs-daemon.service", etc_dir="etc/systemd/user")

    assert gvfs.scan(SystemContext(tmp_path)) is None


@pytest.mark.nix_eval
def test_desktop_glue_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(
        tmp_path,
        "fstrim.timer",
        target="timers.target",
        content=VENDOR_FSTRIM_TIMER,
    )
    dropin_dir = tmp_path / "etc/systemd/system/fstrim.timer.d"
    dropin_dir.mkdir(parents=True)
    (dropin_dir / "override.conf").write_text(
        "[Timer]\nOnCalendar=\nOnCalendar=daily\n",
        encoding="utf-8",
    )

    _write_unit(tmp_path, "power-profiles-daemon.service")

    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "flatpak").touch()

    portals_dir = tmp_path / "usr/share/xdg-desktop-portal/portals"
    portals_dir.mkdir(parents=True)
    (portals_dir / "gtk.portal").write_text("[portal]\n", encoding="utf-8")

    _write_unit(tmp_path, "gvfs-daemon.service", lib_dir="usr/lib/systemd/user")

    context = SystemContext(tmp_path)
    merged = SystemConfiguration()
    for scanner_name, scanner in (
        ("services.fstrim", fstrim),
        ("services.power-profiles-daemon", power_profiles_daemon),
        ("services.flatpak", flatpak),
        ("services.gvfs", gvfs),
        ("xdg.portal", portal),
    ):
        mod = scanner.scan(context)
        assert mod is not None
        merged.merge(emit_config(mod, source=scanner_name, prefix=mod.prefix))

    assert assert_nix_evaluates(merged).ok


@pytest.mark.nix_eval
def test_fstrim_disabled_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _write_unit(tmp_path, "fstrim.timer", content=VENDOR_FSTRIM_TIMER)
    _mask_unit(tmp_path, "fstrim.timer")

    mod = fstrim.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is False
    assert assert_nix_evaluates(mod).ok
