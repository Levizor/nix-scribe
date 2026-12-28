import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from nix_scribe_tools.eval import NixEvalResult

from nix_scribe.export.defaults import DefaultsMode, filter_defaults
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.virtualisation.docker import docker


def _enable_docker_service(root: Path) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / "docker.service").write_text("[Unit]\nDescription=Docker\n")

    wants_dir = root / "etc" / "systemd" / "system" / "multi-user.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / "docker.service").symlink_to("/usr/lib/systemd/system/docker.service")


def _enable_docker_socket(root: Path) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / "docker.service").write_text("[Unit]\nDescription=Docker\n")
    (unit_dir / "docker.socket").write_text("[Unit]\nDescription=Docker Socket\n")

    wants_dir = root / "etc" / "systemd" / "system" / "sockets.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / "docker.socket").symlink_to("/usr/lib/systemd/system/docker.socket")


def _write_daemon_json(root: Path, data: dict[str, Any]) -> None:
    docker_dir = root / "etc" / "docker"
    docker_dir.mkdir(parents=True, exist_ok=True)
    (docker_dir / "daemon.json").write_text(json.dumps(data), encoding="utf-8")


def test_docker_scanner_empty(tmp_path: Path) -> None:
    assert docker.scan(SystemContext(tmp_path)) is None


def test_docker_scanner_config_without_enabled_unit_returns_none(
    tmp_path: Path,
) -> None:
    _write_daemon_json(tmp_path, {"storage-driver": "overlay2"})
    assert docker.scan(SystemContext(tmp_path)) is None


def test_docker_scanner_service_enabled_no_daemon_json(tmp_path: Path) -> None:
    _enable_docker_service(tmp_path)

    mod = docker.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.enableOnBoot is None
    assert mod.storageDriver is None
    assert mod.logDriver is None
    assert mod.listenOptions == []
    assert mod.daemon_settings == {}
    assert mod.resolve_claims() == {"docker"}

    cfg = emit_config(mod, source="virtualisation.docker", prefix=mod.prefix)
    assert cfg.get(("virtualisation", "docker", "enable")).value is True
    assert cfg.get(("virtualisation", "docker", "enableOnBoot")) is None


def test_docker_scanner_socket_only_disables_enable_on_boot(tmp_path: Path) -> None:
    _enable_docker_socket(tmp_path)

    mod = docker.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.enableOnBoot is False

    cfg = emit_config(mod, source="virtualisation.docker", prefix=mod.prefix)
    assert cfg.get(("virtualisation", "docker", "enable")).value is True
    assert cfg.get(("virtualisation", "docker", "enableOnBoot")).value is False


def test_docker_scanner_masked_socket_returns_none(tmp_path: Path) -> None:
    _enable_docker_socket(tmp_path)
    (tmp_path / "etc" / "systemd" / "system" / "docker.socket").symlink_to("/dev/null")

    assert docker.scan(SystemContext(tmp_path)) is None


def test_docker_scanner_masked_service_with_enabled_socket_returns_none(
    tmp_path: Path,
) -> None:
    _enable_docker_socket(tmp_path)
    (tmp_path / "etc" / "systemd" / "system" / "docker.service").symlink_to("/dev/null")

    assert docker.scan(SystemContext(tmp_path)) is None


def test_docker_scanner_bare_tcp_port_strips_leading_colon(tmp_path: Path) -> None:
    _enable_docker_service(tmp_path)
    _write_daemon_json(
        tmp_path,
        {
            "hosts": ["fd://", "tcp://:2375"],
        },
    )

    mod = docker.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.listenOptions == ["/run/docker.sock", "2375"]


def test_docker_scanner_full_daemon_json_mapping(tmp_path: Path) -> None:
    _enable_docker_service(tmp_path)
    _write_daemon_json(
        tmp_path,
        {
            "storage-driver": "overlay2",
            "log-driver": "json-file",
            "log-opts": {
                "max-size": "10m",
                "max-file": "3",
            },
            "live-restore": True,
            "ipv6": True,
            "fixed-cidr-v6": "fd00::/80",
            "registry-mirrors": ["https://mirror.gcr.io"],
            "group": "docker",
            "hosts": ["fd://", "tcp://127.0.0.1:2375"],
        },
    )

    mod = docker.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.storageDriver == "overlay2"
    assert mod.logDriver == "json-file"
    assert mod.listenOptions == ["/run/docker.sock", "127.0.0.1:2375"]
    assert mod.daemon_settings == {
        "log-opts": {
            "max-size": "10m",
            "max-file": "3",
        },
        "live-restore": True,
        "ipv6": True,
        "fixed-cidr-v6": "fd00::/80",
        "registry-mirrors": ["https://mirror.gcr.io"],
    }

    cfg = emit_config(mod, source="virtualisation.docker", prefix=mod.prefix)
    assert cfg.get(("virtualisation", "docker", "storageDriver")).value == "overlay2"
    assert cfg.get(("virtualisation", "docker", "logDriver")).value == "json-file"
    assert cfg.get(("virtualisation", "docker", "listenOptions")).value == [
        "/run/docker.sock",
        "127.0.0.1:2375",
    ]
    assert (
        cfg.get(
            ("virtualisation", "docker", "daemon", "settings", "log-opts", "max-file")
        ).value
        == "3"
    )
    assert (
        cfg.get(
            ("virtualisation", "docker", "daemon", "settings", "live-restore")
        ).value
        is True
    )


def test_docker_scanner_omits_default_log_driver_and_default_hosts(
    tmp_path: Path,
) -> None:
    _enable_docker_service(tmp_path)
    _write_daemon_json(
        tmp_path,
        {
            "log-driver": "journald",
            "hosts": ["unix:///var/run/docker.sock"],
            "group": "custom-group",
        },
    )

    mod = docker.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.logDriver == "journald"
    assert mod.listenOptions == ["/run/docker.sock"]
    assert mod.daemon_settings == {}

    filtered, _ = filter_defaults(
        emit_config(mod, source="virtualisation.docker", prefix=mod.prefix),
        mode=DefaultsMode.KEEP_ENABLE,
    )
    assert filtered.get(("virtualisation", "docker", "logDriver")) is None
    assert filtered.get(("virtualisation", "docker", "listenOptions")) is None


def test_docker_scanner_preserves_non_enum_drivers_in_daemon_settings(
    tmp_path: Path,
) -> None:
    _enable_docker_service(tmp_path)
    _write_daemon_json(
        tmp_path,
        {
            "storage-driver": "vfs",
            "log-driver": "custom-plugin",
        },
    )

    mod = docker.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.storageDriver is None
    assert mod.logDriver is None
    assert mod.daemon_settings == {
        "storage-driver": "vfs",
        "log-driver": "custom-plugin",
    }


def test_docker_scanner_malformed_daemon_json_still_enables(tmp_path: Path) -> None:
    _enable_docker_service(tmp_path)
    docker_dir = tmp_path / "etc" / "docker"
    docker_dir.mkdir(parents=True)
    (docker_dir / "daemon.json").write_text("{broken json", encoding="utf-8")

    mod = docker.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.daemon_settings == {}


@pytest.mark.nix_eval
def test_docker_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_docker_service(tmp_path)
    _write_daemon_json(
        tmp_path,
        {
            "storage-driver": "overlay2",
            "log-driver": "json-file",
            "log-opts": {
                "max-size": "10m",
                "max-file": "3",
            },
            "live-restore": True,
            "ipv6": True,
            "fixed-cidr-v6": "fd00::/80",
            "registry-mirrors": ["https://mirror.gcr.io"],
            "hosts": ["fd://", "tcp://127.0.0.1:2375"],
        },
    )

    mod = docker.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
