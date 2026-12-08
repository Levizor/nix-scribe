from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from nix_scribe.export.file_tree import FileTree
from nix_scribe.export.ir import OptionPath, SystemConfiguration
from nix_scribe.lib.nix_module import NixModule
from nix_scribe.tools.eval import (
    NixEvalResult,
    resolve_nixpkgs_path,
    verify_file_tree,
    verify_nix_file,
    verify_nix_module,
    verify_system_configuration,
)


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
