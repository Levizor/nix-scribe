from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
from nix_scribe_tools.eval import (
    NixEvalResult,
    resolve_nixpkgs_path,
    verify_file_tree,
    verify_nix_file,
    verify_nix_module,
    verify_system_configuration,
)

from nix_scribe.export.file_tree import FileTree
from nix_scribe.export.ir import OptionPath, SystemConfiguration
from nix_scribe.lib.nix_module import NixModule


@pytest.fixture
def sample_root(tmp_path: Path) -> Path:
    """Minimal synthetic target root for end-to-end scan, export, and eval tests."""
    root = tmp_path / "sample-root"
    (root / "boot" / "grub").mkdir(parents=True)
    (root / "boot" / "grub" / "grub.cfg").write_text(
        "# grub config\n", encoding="utf-8"
    )
    (root / "boot" / "grub" / "background.jpg").write_bytes(b"\xff\xd8\xff\xe0demo")

    (root / "etc" / "default").mkdir(parents=True)
    (root / "etc" / "default" / "grub").write_text(
        "GRUB_TIMEOUT=5\n"
        "GRUB_TIMEOUT_STYLE=menu\n"
        "GRUB_DEFAULT=0\n"
        'GRUB_TERMINAL_OUTPUT="gfxterm"\n'
        "GRUB_DISABLE_OS_PROBER=false\n"
        'GRUB_BACKGROUND="/boot/grub/background.jpg"\n',
        encoding="utf-8",
    )

    (root / "usr" / "bin").mkdir(parents=True)
    (root / "usr" / "bin" / "sudo").write_text("", encoding="utf-8")
    (root / "usr" / "bin" / "bash").write_text("", encoding="utf-8")
    (root / "etc" / "sudoers").write_text(
        "root ALL=(ALL) ALL\n%wheel ALL=(ALL) ALL\n", encoding="utf-8"
    )
    (root / "etc" / "passwd").write_text(
        "root:x:0:0:root:/root:/bin/bash\n"
        "alice:x:1000:1000:Alice:/home/alice:/bin/bash\n",
        encoding="utf-8",
    )
    return root


@pytest.fixture(scope="session")
def assert_nix_evaluates() -> Callable[..., NixEvalResult]:
    """Pytest fixture verifying NixModule, SystemConfiguration, FileTree, or Path against NixOS."""
    try:
        nixpkgs_path = resolve_nixpkgs_path()
    except RuntimeError as exc:
        pytest.skip(str(exc))

    def _verify(
        target: NixModule | SystemConfiguration | FileTree | Path,
        *,
        option_paths: Sequence[OptionPath | str] | None = None,
        check_toplevel: bool = True,
        **kwargs: Any,
    ) -> NixEvalResult:
        kwargs.setdefault("nixpkgs", nixpkgs_path)
        if isinstance(target, NixModule):
            return verify_nix_module(target, check_toplevel=check_toplevel, **kwargs)
        if isinstance(target, SystemConfiguration):
            return verify_system_configuration(
                target, check_toplevel=check_toplevel, **kwargs
            )
        if isinstance(target, FileTree):
            return verify_file_tree(
                target,
                option_paths=option_paths,
                check_toplevel=check_toplevel,
                **kwargs,
            )
        if isinstance(target, Path):
            return verify_nix_file(
                target,
                option_paths=option_paths,
                check_toplevel=check_toplevel,
                **kwargs,
            )
        raise TypeError(
            f"Unsupported target type for assert_nix_evaluates: {type(target)}"
        )

    return _verify
