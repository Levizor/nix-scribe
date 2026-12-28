"""Import-boundary checks keeping lib/parsers/ pure and lib/ decoupled from CLI/UI."""

import ast
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parents[2] / "src" / "nix_scribe"
LIB_DIR = SRC_ROOT / "lib"
PARSERS_DIR = LIB_DIR / "parsers"

FORBIDDEN_IN_PARSERS = (
    "os",
    "deepmerge",
    "rich",
    "nix_scribe.cli",
    "nix_scribe.lib.config_reader",
    "nix_scribe.lib.context",
)

FORBIDDEN_IN_LIB = (
    "rich",
    "nix_scribe.cli",
)


def _matches_prefix(module_name: str, prefixes: tuple[str, ...]) -> bool:
    return any(
        module_name == prefix or module_name.startswith(f"{prefix}.")
        for prefix in prefixes
    )


def _collect_violations(directory: Path, forbidden: tuple[str, ...]) -> list[str]:
    violations: list[str] = []
    for py_file in sorted(directory.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        rel = py_file.relative_to(SRC_ROOT)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if _matches_prefix(alias.name, forbidden):
                        violations.append(f"{rel}: imports {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                if _matches_prefix(node.module, forbidden):
                    violations.append(f"{rel}: imports {node.module}")
    return violations


def test_parsers_remain_pure_format_modules():
    violations = _collect_violations(PARSERS_DIR, FORBIDDEN_IN_PARSERS)
    assert not violations, "lib/parsers/ must stay pure:\n" + "\n".join(violations)


def test_lib_does_not_depend_on_cli_or_rich():
    violations = _collect_violations(LIB_DIR, FORBIDDEN_IN_LIB)
    assert not violations, "lib/ must not import cli/ or rich:\n" + "\n".join(
        violations
    )
