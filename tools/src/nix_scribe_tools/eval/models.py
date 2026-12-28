from __future__ import annotations

from dataclasses import dataclass, field


class NixEvalError(RuntimeError):
    """Raised when Nix syntax checking or NixOS module evaluation fails."""

    def __init__(
        self,
        message: str,
        *,
        target: str,
        stderr: str = "",
        returncode: int = 1,
    ) -> None:
        super().__init__(message)
        self.target = target
        self.stderr = stderr
        self.returncode = returncode


@dataclass
class NixEvalResult:
    ok: bool
    target: str
    nixpkgs: str | None = None
    checked_paths: list[str] = field(default_factory=list)
    elapsed_seconds: float = 0.0
    error: str | None = None
