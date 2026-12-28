from __future__ import annotations

import io
import json
import socket
from pathlib import Path
from typing import Any

import pytest
import typer
from nix_scribe_tools.probe import cli as probe_cli, ui as probe_ui
from nix_scribe_tools.probe.cli import app, format_probe_json, format_probe_text
from nix_scribe_tools.probe.models import DistroProbeResult, ProbeReport
from nix_scribe_tools.probe.ui import (
    RichProbeProgress,
    _connect_with_fast_failover,
    _interleave_addrinfo,
)
from rich.console import Console
from typer.testing import CliRunner


def test_interleave_addrinfo_alternates_v4_and_v6() -> None:
    infos = [
        (socket.AF_INET6, 1, 6, "", ("::1", 80)),
        (socket.AF_INET6, 1, 6, "", ("::2", 80)),
        (socket.AF_INET, 1, 6, "", ("1.1.1.1", 80)),
        (socket.AF_INET, 1, 6, "", ("2.2.2.2", 80)),
    ]
    ordered = _interleave_addrinfo(infos)
    assert [item[4][0] for item in ordered] == ["1.1.1.1", "::1", "2.2.2.2", "::2"]


def test_connect_with_fast_failover_switches_to_working_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempted: list[tuple[str, float]] = []

    class FakeSocket:
        def __init__(self, af: int, socktype: int, proto: int) -> None:
            self.af = af
            self.timeout: float = 0.0
            self.closed = False

        def settimeout(self, timeout: float) -> None:
            self.timeout = timeout

        def connect(self, sa: tuple[Any, ...]) -> None:
            attempted.append((sa[0], self.timeout))
            if sa[0] == "dead::1":
                raise TimeoutError("blackholed")

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(
        probe_ui.socket,
        "getaddrinfo",
        lambda host, port, family, stype: [
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("dead::1", port, 0, 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.1", port)),
        ],
    )
    monkeypatch.setattr(probe_ui.socket, "socket", FakeSocket)

    sock = _connect_with_fast_failover(
        ("example.com", 80), connect_timeout=3.0, read_timeout=60.0
    )
    # Interleaving tries IPv4 first here; test dead IPv4 failing over to IPv6 too
    assert sock.timeout == 60.0
    assert attempted == [("10.0.0.1", 3.0)]

    attempted.clear()
    monkeypatch.setattr(
        probe_ui.socket,
        "getaddrinfo",
        lambda host, port, family, stype: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("dead::1", port)),
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:db8::1", port, 0, 0)),
        ],
    )
    sock2 = _connect_with_fast_failover(
        ("example.com", 80), connect_timeout=3.0, read_timeout=45.0
    )
    assert attempted == [("dead::1", 3.0), ("2001:db8::1", 3.0)]
    assert sock2.timeout == 45.0


def test_fast_https_connection_closes_socket_on_tls_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed_flags: list[bool] = []

    class DummyRawSocket:
        def close(self) -> None:
            closed_flags.append(True)

    class FailingTLSContext:
        def wrap_socket(self, sock: Any, server_hostname: str) -> Any:
            raise OSError("TLS handshake failed")

    monkeypatch.setattr(
        probe_ui,
        "_connect_with_fast_failover",
        lambda *a, **kw: DummyRawSocket(),
    )

    conn = probe_ui._FastHTTPSConnection(
        "example.com",
        timeout=socket._GLOBAL_DEFAULT_TIMEOUT,  # type: ignore[arg-type]
        context=FailingTLSContext(),  # type: ignore[arg-type]
    )
    with pytest.raises(OSError, match="TLS handshake failed"):
        conn.connect()
    assert closed_flags == [True]
    assert conn.sock is None


def test_rich_probe_progress_context_and_scoped_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeResponse:
        headers = {"Content-Length": "10"}

        def __init__(self) -> None:
            self._chunks = [b"hello", b"world", b""]

        def read(self, _size: int) -> bytes:
            return self._chunks.pop(0)

        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, *args: Any) -> None:
            pass

    monkeypatch.setattr(probe_ui, "open_url", lambda url, timeout=60: FakeResponse())

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False)
    with RichProbeProgress(console=console) as progress:
        progress.set_status("Starting...")
        with progress.scope("Probing arch: chrony...") as scoped:
            scoped.set_status("Parsing Arch chrony...")
            data = scoped.download("https://example.invalid/chrony", "Arch chrony")
            assert data == b"helloworld"


def test_cli_text_json_output_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured_overrides: list[dict[str, str | None]] = []
    sample_report = ProbeReport(
        nix_package="chrony",
        results=[
            DistroProbeResult(
                distro="arch",
                package="chrony",
                version="4.9-1",
                etc_files=["/etc/chrony.conf"],
                binaries=["/usr/bin/chronyd"],
                related_packages=["chrony-extra"],
            ),
            DistroProbeResult(
                distro="ubuntu",
                package=None,
                resolution_source="unresolved",
                error="Could not resolve 'chrony' for ubuntu via pkgmap",
            ),
        ],
    )

    def fake_probe_package(*args: Any, **kwargs: Any) -> ProbeReport:
        captured_overrides.append(kwargs.get("overrides") or {})
        return sample_report

    monkeypatch.setattr(probe_cli, "probe_package", fake_probe_package)
    runner = CliRunner()

    res_text = runner.invoke(
        app,
        [
            "chrony",
            "--distro",
            "arch",
            "--override",
            "ubuntu=chrony-custom",
            "--override",
            "aur=chrony-git",
        ],
    )
    assert res_text.exit_code == 0, res_text.output
    assert "Package: chrony" in res_text.stdout
    assert "/etc/chrony.conf" in res_text.stdout
    assert "Related packages (same source): chrony-extra" in res_text.stdout
    assert "Error: Could not resolve" in res_text.stdout
    assert captured_overrides[-1]["ubuntu"] == "chrony-custom"
    assert captured_overrides[-1]["aur"] == "chrony-git"

    res_json = runner.invoke(app, ["chrony", "--distro", "arch", "--json"])
    assert res_json.exit_code == 0, res_json.output
    parsed = json.loads(res_json.stdout)
    assert parsed["nix_package"] == "chrony"
    assert parsed["results"][0]["package"] == "chrony"
    assert json.loads(format_probe_json(sample_report)) == parsed

    out_path = tmp_path / "probe.json"
    res_file = runner.invoke(
        app, ["chrony", "--distro", "arch", "--json", "-o", str(out_path)]
    )
    assert res_file.exit_code == 0
    assert json.loads(out_path.read_text(encoding="utf-8")) == parsed

    res_bad = runner.invoke(app, ["chrony", "--distro", "gentoo"])
    assert res_bad.exit_code != 0
    assert "Unsupported distro(s): gentoo" in typer.unstyle(res_bad.output)

    res_bad_override = runner.invoke(app, ["chrony", "--override", "invalidformat"])
    assert res_bad_override.exit_code != 0
    assert "use distro=package" in typer.unstyle(res_bad_override.output)

    res_bad_override_distro = runner.invoke(
        app, ["chrony", "--override", "gentoo=chrony"]
    )
    assert res_bad_override_distro.exit_code != 0
    assert "Unsupported distro 'gentoo'" in typer.unstyle(
        res_bad_override_distro.output
    )

    text_out = format_probe_text(sample_report)
    assert "=== ubuntu: <unresolved> [unresolved] ===" in text_out
