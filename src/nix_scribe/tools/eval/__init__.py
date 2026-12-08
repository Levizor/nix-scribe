from __future__ import annotations

from nix_scribe.tools.eval.cli import app, format_eval_json, format_eval_text
from nix_scribe.tools.eval.models import NixEvalError, NixEvalResult
from nix_scribe.tools.eval.nix_expr import (
    DEFAULT_SYSTEM,
    NIXPKGS_ENV_VAR,
    build_eval_expression,
    resolve_nixpkgs_path,
)
from nix_scribe.tools.eval.verifier import (
    check_nix_syntax,
    verify_file_tree,
    verify_nix_file,
    verify_nix_module,
    verify_system_configuration,
)

__all__ = [
    "DEFAULT_SYSTEM",
    "NIXPKGS_ENV_VAR",
    "NixEvalError",
    "NixEvalResult",
    "app",
    "build_eval_expression",
    "check_nix_syntax",
    "format_eval_json",
    "format_eval_text",
    "resolve_nixpkgs_path",
    "verify_file_tree",
    "verify_nix_file",
    "verify_nix_module",
    "verify_system_configuration",
]
