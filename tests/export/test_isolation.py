import ast
from pathlib import Path

EXPORT_DIR = Path(__file__).resolve().parents[2] / "src" / "nix_scribe" / "export"

ALLOWED_INTERNAL_IMPORTS = (
    "nix_scribe.export",
    "nix_scribe.lib.asset",
)


def _is_allowed_internal(module_name: str) -> bool:
    if not (module_name == "nix_scribe" or module_name.startswith("nix_scribe.")):
        return True
    return any(
        module_name == allowed or module_name.startswith(f"{allowed}.")
        for allowed in ALLOWED_INTERNAL_IMPORTS
    )


def _check_file_imports(file_path: Path) -> list[str]:
    tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
    rel_depth = len(file_path.relative_to(EXPORT_DIR).parts) - 1
    violations: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not _is_allowed_internal(alias.name):
                    violations.append(f"{file_path.name}: imports {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            if node.level > rel_depth + 1:
                violations.append(
                    f"{file_path.name}: relative import escapes export/ (level={node.level}, module={node.module})"
                )
            elif (
                node.level == 0
                and node.module
                and not _is_allowed_internal(node.module)
            ):
                violations.append(f"{file_path.name}: imports {node.module}")

    return violations


def test_export_package_only_imports_allowed_internal_modules():
    py_files = sorted(EXPORT_DIR.rglob("*.py"))
    assert py_files, "Expected Python modules in src/nix_scribe/export/"

    violations: list[str] = []
    for py_file in py_files:
        violations.extend(_check_file_imports(py_file))

    assert not violations, "export/ must remain isolated:\n" + "\n".join(violations)
