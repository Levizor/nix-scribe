from __future__ import annotations

import http.client
import socket
import ssl
import urllib.request
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import Any

from rich.console import Console, Group
from rich.live import Live
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    SpinnerColumn,
    TaskID,
    TextColumn,
    TimeElapsedColumn,
    TransferSpeedColumn,
)

from nix_scribe.tools.probe.models import USER_AGENT

DOWNLOAD_CHUNK_SIZE = 65536
DEFAULT_CONNECT_TIMEOUT = 3.0


def _interleave_addrinfo(
    infos: list[Any],
) -> list[Any]:
    v6 = [i for i in infos if i[0] == socket.AF_INET6]
    v4 = [i for i in infos if i[0] == socket.AF_INET]
    other = [i for i in infos if i[0] not in (socket.AF_INET, socket.AF_INET6)]
    ordered: list[Any] = []
    for idx in range(max(len(v4), len(v6))):
        if idx < len(v4):
            ordered.append(v4[idx])
        if idx < len(v6):
            ordered.append(v6[idx])
    ordered.extend(other)
    return ordered


def _connect_with_fast_failover(
    address: tuple[str, int],
    *,
    connect_timeout: float,
    read_timeout: float,
    source_address: tuple[str, int] | None = None,
) -> socket.socket:
    host, port = address
    infos = _interleave_addrinfo(socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM))
    last_err: OSError | None = None
    for af, socktype, proto, _, sa in infos:
        sock: socket.socket | None = None
        try:
            sock = socket.socket(af, socktype, proto)
            sock.settimeout(connect_timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect(sa)
            sock.settimeout(read_timeout)
            return sock
        except OSError as err:
            last_err = err
            if sock is not None:
                sock.close()
    if last_err is not None:
        raise last_err
    raise OSError(f"getaddrinfo returned an empty list for {host}:{port}")


class _FastHTTPConnection(http.client.HTTPConnection):
    connect_timeout: float = DEFAULT_CONNECT_TIMEOUT

    def connect(self) -> None:
        read_timeout = (
            float(self.timeout) if isinstance(self.timeout, (int, float)) else 60.0
        )
        self.sock = _connect_with_fast_failover(
            (self.host, self.port),
            connect_timeout=min(self.connect_timeout, read_timeout),
            read_timeout=read_timeout,
            source_address=self.source_address,
        )
        if self._tunnel_host:
            self._tunnel()


class _FastHTTPSConnection(http.client.HTTPSConnection):
    connect_timeout: float = DEFAULT_CONNECT_TIMEOUT

    def connect(self) -> None:
        read_timeout = (
            float(self.timeout) if isinstance(self.timeout, (int, float)) else 60.0
        )
        raw_sock = _connect_with_fast_failover(
            (self.host, self.port),
            connect_timeout=min(self.connect_timeout, read_timeout),
            read_timeout=read_timeout,
            source_address=self.source_address,
        )
        try:
            if self._tunnel_host:
                self.sock = raw_sock
                self._tunnel()
                server_hostname = self._tunnel_host
            else:
                server_hostname = self.host
            self.sock = self._context.wrap_socket(
                raw_sock, server_hostname=server_hostname
            )
        except Exception:
            raw_sock.close()
            self.sock = None
            raise


class _FastHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(_FastHTTPConnection, req)


class _FastHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self) -> None:
        super().__init__(context=ssl.create_default_context())

    def https_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(_FastHTTPSConnection, req, context=self._context)


_OPENER = urllib.request.build_opener(_FastHTTPHandler(), _FastHTTPSHandler())


def open_url(url: str, *, timeout: int = 60) -> Any:
    """Opens a URL with fast per-address connect failover and configurable read timeout."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return _OPENER.open(req, timeout=timeout)


class ProbeProgress:
    """Progress reporter interface for long-running probe operations."""

    def set_status(self, message: str) -> None:
        pass

    def download(self, url: str, label: str, *, timeout: int = 60) -> bytes:
        with open_url(url, timeout=timeout) as resp:
            return resp.read()

    @contextmanager
    def scope(self, label: str) -> Iterator[ProbeProgress]:
        yield self


class _ScopedRichProgress(ProbeProgress):
    """Per-distro progress handle updating its own spinner row on a shared RichProbeProgress."""

    def __init__(self, parent: RichProbeProgress, task_id: TaskID) -> None:
        self._parent = parent
        self._task_id = task_id

    def set_status(self, message: str) -> None:
        self._parent.update_task(self._task_id, message)

    def download(self, url: str, label: str, *, timeout: int = 60) -> bytes:
        return self._parent.download(url, label, timeout=timeout)


class RichProbeProgress(ProbeProgress, AbstractContextManager["RichProbeProgress"]):
    """Transient Rich progress UI on stderr with per-distro spinners and parallel download bars."""

    def __init__(self, console: Console | None = None) -> None:
        self._console = console or Console(stderr=True)
        self._status_progress = Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            TimeElapsedColumn(),
            console=self._console,
        )
        self._download_progress = Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            DownloadColumn(),
            TransferSpeedColumn(),
            TimeElapsedColumn(),
            console=self._console,
        )
        self._live = Live(
            Group(self._status_progress, self._download_progress),
            console=self._console,
            transient=True,
            refresh_per_second=12,
        )
        self._status_task: TaskID | None = None

    def __enter__(self) -> RichProbeProgress:
        self._live.__enter__()
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self._live.__exit__(*exc_info)

    def update_task(self, task_id: TaskID, message: str) -> None:
        self._status_progress.update(task_id, description=f"[bold cyan]{message}[/]")

    def set_status(self, message: str) -> None:
        if self._status_task is None:
            self._status_task = self._status_progress.add_task(
                f"[bold cyan]{message}[/]", total=None
            )
        else:
            self.update_task(self._status_task, message)

    @contextmanager
    def scope(self, label: str) -> Iterator[ProbeProgress]:
        task_id = self._status_progress.add_task(f"[bold cyan]{label}[/]", total=None)
        try:
            yield _ScopedRichProgress(self, task_id)
        finally:
            self._status_progress.remove_task(task_id)

    def download(self, url: str, label: str, *, timeout: int = 60) -> bytes:
        dl_task = self._download_progress.add_task(
            f"[dim]Connecting: {label}...[/]", total=None
        )
        try:
            with open_url(url, timeout=timeout) as resp:
                raw_len = resp.headers.get("Content-Length")
                total = int(raw_len) if raw_len and raw_len.isdigit() else None
                self._download_progress.update(
                    dl_task,
                    description=f"[dim]Downloading: {label}[/]",
                    total=total,
                )
                chunks: list[bytes] = []
                while True:
                    chunk = resp.read(DOWNLOAD_CHUNK_SIZE)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    self._download_progress.advance(dl_task, len(chunk))
                return b"".join(chunks)
        finally:
            self._download_progress.remove_task(dl_task)
