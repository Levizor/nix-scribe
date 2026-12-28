"""Select pytest -m nix_eval test files affected by a list of changed paths.

Prints two lines suitable for ``$GITHUB_OUTPUT``:
    mode=none|targeted|all
    files=<space-separated test paths>
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

FULL_SUITE_PREFIXES = (
    "src/nix_scribe/lib/",
    "tools/src/nix_scribe_tools/eval/",
    "nix/",
)
FULL_SUITE_EXACT = frozenset(
    {
        "src/nix_scribe/nixscribe.py",
        "tests/conftest.py",
        "pyproject.toml",
        "uv.lock",
        "flake.nix",
        "flake.lock",
        ".github/workflows/nix-eval.yml",
        ".github/scripts/select_nix_eval_tests.py",
    }
)
# Package-discovery managers don't define NixOS module syntax or option schemas.
IGNORED_LIB_PREFIXES = ("src/nix_scribe/lib/packages/",)


def _has_nix_eval_marker(path: Path) -> bool:
    return path.is_file() and "mark.nix_eval" in path.read_text(encoding="utf-8")


def _file_to_dotted_module(rel_path: str, prefix: str) -> str | None:
    if not rel_path.startswith(prefix) or not rel_path.endswith(".py"):
        return None
    if rel_path.endswith("/__init__.py"):
        return None
    stem = rel_path.removeprefix("src/").removesuffix(".py")
    return stem.replace("/", ".")


def _collect_imports(py_file: Path) -> set[str]:
    try:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    except SyntaxError:
        return set()

    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
            for alias in node.names:
                imports.add(f"{node.module}.{alias.name}")
    return imports


def _build_test_import_index(repo_root: Path) -> dict[Path, set[str]]:
    scanners_tests_dir = repo_root / "tests" / "scanners"
    if not scanners_tests_dir.is_dir():
        return {}
    return {
        test_file: _collect_imports(test_file)
        for test_file in sorted(scanners_tests_dir.rglob("test_*.py"))
        if _has_nix_eval_marker(test_file)
    }


def _triggers_full_suite(rel_path: str) -> bool:
    if rel_path in FULL_SUITE_EXACT:
        return True
    if any(rel_path.startswith(p) for p in IGNORED_LIB_PREFIXES):
        return False
    return any(rel_path.startswith(p) for p in FULL_SUITE_PREFIXES)


def select_tests(
    changed_paths: list[str], repo_root: Path = Path(".")
) -> tuple[str, list[str]]:
    """Returns (mode, sorted_test_paths) where mode is 'none', 'targeted', or 'all'."""
    normalized = [p.strip().replace("\\", "/") for p in changed_paths if p.strip()]
    if any(_triggers_full_suite(p) for p in normalized):
        return "all", []

    selected: set[str] = set()
    target_modules: set[str] = set()

    for rel in normalized:
        if rel.startswith("src/nix_scribe/export/"):
            export_dir = repo_root / "tests" / "export"
            if export_dir.is_dir():
                for tf in sorted(export_dir.glob("test_*.py")):
                    if _has_nix_eval_marker(tf):
                        selected.add(tf.relative_to(repo_root).as_posix())
            root_eval = repo_root / "tests" / "test_nix_eval.py"
            if _has_nix_eval_marker(root_eval):
                selected.add("tests/test_nix_eval.py")
            continue

        scanner_mod = _file_to_dotted_module(rel, "src/nix_scribe/scanners/")
        if scanner_mod:
            target_modules.add(scanner_mod)
            continue

        contract_mod = _file_to_dotted_module(rel, "src/nix_scribe/modules/nixos/")
        if contract_mod:
            target_modules.add(contract_mod)
            # Contract changes also affect the paired scanner's nix_eval test.
            target_modules.add(
                contract_mod.replace(
                    "nix_scribe.modules.nixos.", "nix_scribe.scanners.", 1
                )
            )
            continue

        if rel in ("tests/test_nix_eval.py",) or (
            rel.startswith(("tests/scanners/", "tests/export/")) and rel.endswith(".py")
        ):
            if _has_nix_eval_marker(repo_root / rel):
                selected.add(rel)

    if target_modules:
        import_index = _build_test_import_index(repo_root)
        for test_file, imports in import_index.items():
            if imports & target_modules:
                selected.add(test_file.relative_to(repo_root).as_posix())

    if not selected:
        return "none", []
    return "targeted", sorted(selected)


def main() -> int:
    changed = sys.argv[1:] if len(sys.argv) > 1 else sys.stdin.read().splitlines()
    mode, files = select_tests(changed)
    print(f"mode={mode}")
    print(f"files={' '.join(files)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
