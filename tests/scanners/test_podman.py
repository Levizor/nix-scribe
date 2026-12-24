import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.virtualisation.podman import podman
from nix_scribe.tools.eval import NixEvalResult


def _install_podman_bin(root: Path) -> None:
    bin_dir = root / "usr" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    (bin_dir / "podman").write_bytes(b"\x7fELFpodman-binary")


def _enable_unit(root: Path, unit: str, target: str) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / unit).write_text(f"[Unit]\nDescription={unit}\n", encoding="utf-8")

    wants_dir = root / "etc" / "systemd" / "system" / f"{target}.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit).symlink_to(f"/usr/lib/systemd/system/{unit}")


def _write_default_network(root: Path, data: dict[str, Any]) -> None:
    net_dir = root / "etc" / "containers" / "networks"
    net_dir.mkdir(parents=True, exist_ok=True)
    (net_dir / "podman.json").write_text(json.dumps(data), encoding="utf-8")


def test_podman_scanner_empty(tmp_path: Path) -> None:
    assert podman.scan(SystemContext(tmp_path)) is None


def test_podman_scanner_network_file_without_binary_or_unit_returns_none(
    tmp_path: Path,
) -> None:
    _write_default_network(tmp_path, {"dns_enabled": True})
    assert podman.scan(SystemContext(tmp_path)) is None


def test_podman_scanner_binary_only_enables_daemonless(tmp_path: Path) -> None:
    _install_podman_bin(tmp_path)

    mod = podman.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.dockerCompat is None
    assert mod.dockerSocket_enable is None
    assert mod.defaultNetwork_settings == {}
    assert mod.resolve_claims() == {"podman"}

    cfg = emit_config(mod, source="virtualisation.podman", prefix=mod.prefix)
    assert cfg.get(("virtualisation", "podman", "enable")).value is True
    assert cfg.get(("virtualisation", "podman", "dockerCompat")) is None
    assert cfg.get(("virtualisation", "podman", "dockerSocket", "enable")) is None


def test_podman_scanner_socket_unit_enables_without_docker_socket(
    tmp_path: Path,
) -> None:
    _enable_unit(tmp_path, "podman.socket", "sockets.target")

    mod = podman.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.dockerCompat is None
    assert mod.dockerSocket_enable is None


def test_podman_scanner_masked_socket_without_binary_returns_none(
    tmp_path: Path,
) -> None:
    _enable_unit(tmp_path, "podman.socket", "sockets.target")
    (tmp_path / "etc" / "systemd" / "system" / "podman.socket").symlink_to("/dev/null")

    assert podman.scan(SystemContext(tmp_path)) is None


def test_podman_scanner_fedora_arch_profile_docker_compat(tmp_path: Path) -> None:
    _install_podman_bin(tmp_path)
    profile_dir = tmp_path / "etc" / "profile.d"
    profile_dir.mkdir(parents=True)
    (profile_dir / "podman-docker.sh").write_text(
        "export DOCKER_HOST=unix:///run/podman/podman.sock\n",
        encoding="utf-8",
    )

    mod = podman.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.dockerCompat is True
    assert mod.dockerSocket_enable is None


def test_podman_scanner_docker_compat_with_socket_enables_docker_socket(
    tmp_path: Path,
) -> None:
    _install_podman_bin(tmp_path)
    _enable_unit(tmp_path, "podman.socket", "sockets.target")
    profile_dir = tmp_path / "etc" / "profile.d"
    profile_dir.mkdir(parents=True)
    (profile_dir / "podman-docker.sh").write_text(
        "export DOCKER_HOST=unix:///run/podman/podman.sock\n",
        encoding="utf-8",
    )

    mod = podman.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.dockerCompat is True
    assert mod.dockerSocket_enable is True

    cfg = emit_config(mod, source="virtualisation.podman", prefix=mod.prefix)
    assert cfg.get(("virtualisation", "podman", "dockerCompat")).value is True
    assert cfg.get(("virtualisation", "podman", "dockerSocket", "enable")).value is True


def test_podman_scanner_ubuntu_docker_shim_script(tmp_path: Path) -> None:
    _install_podman_bin(tmp_path)
    (tmp_path / "usr" / "bin" / "docker").write_text(
        '#!/bin/sh\nexec /usr/bin/podman "$@"\n',
        encoding="utf-8",
    )

    mod = podman.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.dockerCompat is True


def test_podman_scanner_docker_symlink_to_podman(tmp_path: Path) -> None:
    _install_podman_bin(tmp_path)
    local_bin = tmp_path / "usr" / "local" / "bin"
    local_bin.mkdir(parents=True)
    (local_bin / "docker").symlink_to("/usr/bin/podman")

    mod = podman.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.dockerCompat is True


def test_podman_scanner_ignores_real_docker_elf_binary(tmp_path: Path) -> None:
    _install_podman_bin(tmp_path)
    (tmp_path / "usr" / "bin" / "docker").write_bytes(b"\x7fELFreal-docker-podman")

    mod = podman.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.dockerCompat is None


def test_podman_scanner_skips_docker_compat_when_docker_is_active(
    tmp_path: Path,
) -> None:
    _install_podman_bin(tmp_path)
    _enable_unit(tmp_path, "podman.socket", "sockets.target")
    _enable_unit(tmp_path, "docker.service", "multi-user.target")
    profile_dir = tmp_path / "etc" / "profile.d"
    profile_dir.mkdir(parents=True)
    (profile_dir / "podman-docker.sh").write_text("# shim\n", encoding="utf-8")

    mod = podman.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.dockerCompat is None
    assert mod.dockerSocket_enable is None


def test_podman_scanner_socket_dropin_enables_docker_socket(tmp_path: Path) -> None:
    _install_podman_bin(tmp_path)
    dropin_dir = tmp_path / "etc" / "systemd" / "system" / "podman.socket.d"
    dropin_dir.mkdir(parents=True)
    (dropin_dir / "docker-compat.conf").write_text(
        "[Socket]\nSymlinks=/run/docker.sock\n",
        encoding="utf-8",
    )

    mod = podman.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.dockerCompat is None
    assert mod.dockerSocket_enable is True


def test_podman_scanner_default_network_strips_defaults_and_ephemeral_keys(
    tmp_path: Path,
) -> None:
    _install_podman_bin(tmp_path)
    _write_default_network(
        tmp_path,
        {
            "name": "podman",
            "id": "2f259bab93aaaaa2542ba43ef33eb990d0999ee1b9924b557b7be53c0b7a1bb9",
            "driver": "bridge",
            "network_interface": "podman0",
            "created": "2024-01-15T12:00:00Z",
            "subnets": [{"subnet": "10.88.0.0/16", "gateway": "10.88.0.1"}],
            "ipv6_enabled": False,
            "internal": False,
            "dns_enabled": False,
            "ipam_options": {"driver": "host-local"},
        },
    )

    mod = podman.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.defaultNetwork_settings == {}


def test_podman_scanner_default_network_preserves_overrides(tmp_path: Path) -> None:
    _install_podman_bin(tmp_path)
    _write_default_network(
        tmp_path,
        {
            "name": "podman",
            "id": "2f259bab93aaaaa2542ba43ef33eb990d0999ee1b9924b557b7be53c0b7a1bb9",
            "driver": "bridge",
            "network_interface": "podman0",
            "created": "2024-01-15T12:00:00Z",
            "subnets": [{"subnet": "10.89.0.0/16", "gateway": "10.89.0.1"}],
            "ipv6_enabled": True,
            "internal": False,
            "dns_enabled": True,
            "ipam_options": {"driver": "host-local"},
        },
    )

    mod = podman.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.defaultNetwork_settings == {
        "subnets": [{"subnet": "10.89.0.0/16", "gateway": "10.89.0.1"}],
        "ipv6_enabled": True,
        "dns_enabled": True,
    }

    cfg = emit_config(mod, source="virtualisation.podman", prefix=mod.prefix)
    assert (
        cfg.get(
            ("virtualisation", "podman", "defaultNetwork", "settings", "dns_enabled")
        ).value
        is True
    )
    assert (
        cfg.get(
            ("virtualisation", "podman", "defaultNetwork", "settings", "ipv6_enabled")
        ).value
        is True
    )


def test_podman_scanner_malformed_network_json_still_enables(tmp_path: Path) -> None:
    _install_podman_bin(tmp_path)
    net_dir = tmp_path / "etc" / "containers" / "networks"
    net_dir.mkdir(parents=True)
    (net_dir / "podman.json").write_text("{not valid json", encoding="utf-8")

    mod = podman.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.defaultNetwork_settings == {}


def test_podman_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "virtualisation.podman" in scanners


@pytest.mark.nix_eval
def test_podman_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_podman_bin(tmp_path)
    _enable_unit(tmp_path, "podman.socket", "sockets.target")
    profile_dir = tmp_path / "etc" / "profile.d"
    profile_dir.mkdir(parents=True)
    (profile_dir / "podman-docker.sh").write_text(
        "export DOCKER_HOST=unix:///run/podman/podman.sock\n",
        encoding="utf-8",
    )
    _write_default_network(
        tmp_path,
        {
            "name": "podman",
            "driver": "bridge",
            "dns_enabled": True,
            "ipv6_enabled": True,
            "subnets": [{"subnet": "10.89.0.0/16", "gateway": "10.89.0.1"}],
        },
    )

    mod = podman.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
