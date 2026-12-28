from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Asset:
    """Immutable in-memory file asset (text or binary) emitted alongside Nix config.

    Sanitizes filenames so they are safe both in the Nix store and as unquoted
    relative Nix path literals (``./<filename>``).
    """

    target_filename: str
    content: str | bytes

    def __post_init__(self) -> None:
        if not self.target_filename:
            raise ValueError("Asset target_filename must not be empty.")
        # Exclude '?' and '=' too so unquoted Nix path literals (`./foo?a=1`) stay valid.
        sanitized = re.sub(r"[^a-zA-Z0-9\+\.\_\-]", "-", self.target_filename)
        if sanitized in (".", ".."):
            raise ValueError(
                f"Asset target_filename must not be '.' or '..': {self.target_filename!r}"
            )
        object.__setattr__(self, "target_filename", sanitized)

    def __str__(self) -> str:
        return f"./{self.target_filename}"

    def __repr__(self) -> str:
        return f"Asset(target={self.target_filename}, content_len={len(self.content)})"
