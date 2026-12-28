import importlib.util
from pathlib import Path

SCRIPT_PATH = (
    Path(__file__).resolve().parents[2]
    / ".github"
    / "scripts"
    / "select_nix_eval_tests.py"
)
_SPEC = importlib.util.spec_from_file_location("select_nix_eval_tests", SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
selector = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(selector)


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_select_tests_targeted_grouped_and_contracts(tmp_path: Path) -> None:
    _write(
        tmp_path / "tests" / "scanners" / "test_wayland_wms.py",
        "import pytest\nfrom nix_scribe.scanners.programs import hyprland\n"
        "@pytest.mark.nix_eval\ndef test_a(): pass\n",
    )
    _write(
        tmp_path / "tests" / "scanners" / "test_chrony.py",
        "import pytest\nfrom nix_scribe.scanners.services.chrony import chrony\n"
        "@pytest.mark.nix_eval\ndef test_b(): pass\n",
    )
    _write(
        tmp_path / "tests" / "scanners" / "test_no_eval.py",
        "from nix_scribe.scanners.services.chrony import chrony\ndef test_c(): pass\n",
    )
    _write(
        tmp_path / "tests" / "export" / "test_classic.py",
        "import pytest\n@pytest.mark.nix_eval\ndef test_d(): pass\n",
    )
    _write(
        tmp_path / "tests" / "test_nix_eval.py",
        "import pytest\n@pytest.mark.nix_eval\ndef test_e(): pass\n",
    )

    assert selector.select_tests(
        ["src/nix_scribe/modules/nixos/services/chrony.py"], repo_root=tmp_path
    ) == ("targeted", ["tests/scanners/test_chrony.py"])

    assert selector.select_tests(
        ["src/nix_scribe/scanners/programs/hyprland.py"], repo_root=tmp_path
    ) == ("targeted", ["tests/scanners/test_wayland_wms.py"])

    assert selector.select_tests(
        ["src/nix_scribe/export/flake.py"], repo_root=tmp_path
    ) == ("targeted", ["tests/export/test_classic.py", "tests/test_nix_eval.py"])

    assert selector.select_tests(
        ["src/nix_scribe/lib/emitter.py"], repo_root=tmp_path
    ) == (
        "all",
        [],
    )
    assert selector.select_tests(
        ["src/nix_scribe/lib/packages/managers/flatpak.py"], repo_root=tmp_path
    ) == ("none", [])
    assert selector.select_tests(["README.md"], repo_root=tmp_path) == ("none", [])
