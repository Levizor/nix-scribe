from __future__ import annotations

import importlib.metadata
import sys
from pathlib import Path

import pytest

from nix_scribe.lib.loader import (
    PluginLoadError,
    ScannerLoader,
    discover_entry_point_scanners,
)
from nix_scribe.lib.registry import Scanner, ScannerRegistry


def test_scanner_loader_discovery_logic():
    from nix_scribe.lib.registry import ScannerRegistry

    registry = ScannerRegistry()
    saved = dict(registry._modules)
    registry.clear()

    try:
        pkg_dir = Path(__file__).parent / "test_loader_pkg"
        loader = ScannerLoader(
            scanners_package="tests.test_loader.test_loader_pkg", path=pkg_dir
        )
        modules = loader.discover()

        assert "dummy" in modules
        mod = modules["dummy"]
        assert mod.name == "dummy"
    finally:
        registry._modules = saved


def test_scanner_loader_real_discovery():
    loader = ScannerLoader()
    modules = loader.discover()

    assert len(modules) > 0
    # Check for a few well-known modules
    assert "programs.bash" in modules
    assert "programs.git" in modules

    assert modules["programs.bash"].name == "programs.bash"


def _write_plugin(path: Path, scanner_name: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""from nix_scribe.lib.registry import Scanner

plugin_scanner = Scanner("{scanner_name}")


@plugin_scanner.scanner()
def scan():
    return None
""",
        encoding="utf-8",
    )


def test_single_file_plugins_same_stem_do_not_collide(tmp_path: Path) -> None:
    plugin_a = tmp_path / "a" / "plugin.py"
    plugin_b = tmp_path / "b" / "plugin.py"
    _write_plugin(plugin_a, "test.plugin.a")
    _write_plugin(plugin_b, "test.plugin.b")

    original_sys_path = list(sys.path)
    try:
        found_a = ScannerLoader(scanners_package=None, path=plugin_a).discover()
        found_b = ScannerLoader(scanners_package=None, path=plugin_b).discover()
        assert list(found_a) == ["test.plugin.a"]
        assert list(found_b) == ["test.plugin.b"]
        assert sys.path == original_sys_path
    finally:
        ScannerRegistry()._modules.pop("test.plugin.a", None)
        ScannerRegistry()._modules.pop("test.plugin.b", None)


def test_directory_plugin_loads_nested_files_without_init(tmp_path: Path) -> None:
    plugin_dir = tmp_path / "plugins"
    _write_plugin(plugin_dir / "nested" / "custom.py", "test.plugin.nested")

    original_sys_path = list(sys.path)
    try:
        found = ScannerLoader(scanners_package=None, path=plugin_dir).discover()
        assert list(found) == ["test.plugin.nested"]
        assert sys.path == original_sys_path
    finally:
        ScannerRegistry()._modules.pop("test.plugin.nested", None)


def test_broken_plugin_raises_plugin_load_error(tmp_path: Path) -> None:
    broken = tmp_path / "broken.py"
    broken.write_text("raise RuntimeError('boom')\n", encoding="utf-8")

    with pytest.raises(PluginLoadError, match="boom"):
        ScannerLoader(scanners_package=None, path=broken).discover()


def test_discover_entry_point_scanners(monkeypatch: pytest.MonkeyPatch) -> None:
    ep_scanner = Scanner("test.ep.scanner", register=False)

    @ep_scanner.scanner()
    def _scan() -> None:
        return None

    class FakeEntryPoint:
        name = "fake"
        value = "fake_pkg:scanner"

        def load(self) -> Scanner:
            return ep_scanner

    monkeypatch.setattr(
        importlib.metadata,
        "entry_points",
        lambda *, group: [FakeEntryPoint()] if group == "nix_scribe.scanners" else [],
    )
    found = discover_entry_point_scanners()
    assert found == {"test.ep.scanner": ep_scanner}


def test_directory_plugin_supports_relative_imports_and_skips_tests(
    tmp_path: Path,
) -> None:
    plugin_dir = tmp_path / "rel_plugin"
    sub_dir = plugin_dir / "sub"
    sub_dir.mkdir(parents=True)
    (sub_dir / "helper.py").write_text('NAME = "test.plugin.rel"\n', encoding="utf-8")
    (sub_dir / "scanner.py").write_text(
        """from nix_scribe.lib.registry import Scanner
from .helper import NAME

def _make():
    s = Scanner(NAME, register=False)
    s.scanner()(lambda: None)
    return s

_make()
""",
        encoding="utf-8",
    )
    (plugin_dir / "test_ignored.py").write_text(
        "raise RuntimeError('should be skipped')\n", encoding="utf-8"
    )

    found = ScannerLoader(scanners_package=None, path=plugin_dir).discover()
    assert list(found) == ["test.plugin.rel"]


def test_plugin_does_not_reexport_imported_scanner(tmp_path: Path) -> None:
    plugin = tmp_path / "reexport.py"
    plugin.write_text(
        "from nix_scribe.scanners.programs.git import git\n", encoding="utf-8"
    )

    found = ScannerLoader(scanners_package=None, path=plugin).discover()
    assert found == {}


@pytest.mark.parametrize(
    "factory_result",
    [None, [], {"wrong_key": Scanner("actual_name", register=False)}],
)
def test_entry_point_factory_rejects_invalid_returns(
    monkeypatch: pytest.MonkeyPatch, factory_result: object
) -> None:
    class BadEntryPoint:
        name = "bad"
        value = "bad_pkg:factory"

        def load(self):
            return lambda: factory_result

    monkeypatch.setattr(
        importlib.metadata,
        "entry_points",
        lambda *, group: [BadEntryPoint()] if group == "nix_scribe.scanners" else [],
    )
    with pytest.raises(PluginLoadError):
        discover_entry_point_scanners()


def test_entry_point_factory_exception_wrapped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class BoomEntryPoint:
        name = "boom"
        value = "boom_pkg:factory"

        def load(self):
            def _boom():
                raise RuntimeError("factory boom")

            return _boom

    monkeypatch.setattr(
        importlib.metadata,
        "entry_points",
        lambda *, group: [BoomEntryPoint()] if group == "nix_scribe.scanners" else [],
    )
    with pytest.raises(PluginLoadError, match="factory boom"):
        discover_entry_point_scanners()


def test_directory_plugin_does_not_reexecute_imported_sibling(
    tmp_path: Path,
) -> None:
    plugin_dir = tmp_path / "no_reexec"
    plugin_dir.mkdir()
    counter_file = tmp_path / "count.txt"
    (plugin_dir / "a_importer.py").write_text(
        "from .b_helper import VALUE\n", encoding="utf-8"
    )
    (plugin_dir / "b_helper.py").write_text(
        f"""from pathlib import Path
from nix_scribe.lib.registry import Scanner

p = Path({str(counter_file)!r})
p.write_text(p.read_text() + "x" if p.exists() else "x", encoding="utf-8")
VALUE = 1
s = Scanner("test.plugin.b_once", register=False)
s.scanner()(lambda: None)
""",
        encoding="utf-8",
    )

    found = ScannerLoader(scanners_package=None, path=plugin_dir).discover()
    assert list(found) == ["test.plugin.b_once"]
    assert counter_file.read_text(encoding="utf-8") == "x"


def test_directory_plugin_loads_real_subpackage_init_and_cross_module_factory(
    tmp_path: Path,
) -> None:
    plugin_dir = tmp_path / "init_and_factory"
    sub_dir = plugin_dir / "sub"
    sub_dir.mkdir(parents=True)
    (sub_dir / "__init__.py").write_text('SUB_CONST = "test.plugin.sub_init"\n')
    (sub_dir / "factory.py").write_text(
        """from nix_scribe.lib.registry import Scanner

def make_scanner(name: str) -> Scanner:
    s = Scanner(name, register=False)
    s.scanner()(lambda: None)
    return s
""",
        encoding="utf-8",
    )
    (plugin_dir / "top.py").write_text(
        """from .sub import SUB_CONST
from .sub.factory import make_scanner

make_scanner(SUB_CONST)
""",
        encoding="utf-8",
    )

    found = ScannerLoader(scanners_package=None, path=plugin_dir).discover()
    assert list(found) == ["test.plugin.sub_init"]


def test_discover_entry_point_scanners_warns_on_collision(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    s1 = Scanner("test.ep.dup", register=False)
    s1.scanner()(lambda: None)
    s2 = Scanner("test.ep.dup", register=False)
    s2.scanner()(lambda: None)

    class FakeEP:
        def __init__(self, name: str, scanner: Scanner) -> None:
            self.name = name
            self.value = f"pkg:{name}"
            self._scanner = scanner

        def load(self) -> Scanner:
            return self._scanner

    monkeypatch.setattr(
        importlib.metadata,
        "entry_points",
        lambda *, group: [FakeEP("first", s1), FakeEP("second", s2)]
        if group == "nix_scribe.scanners"
        else [],
    )
    with caplog.at_level("WARNING"):
        found = discover_entry_point_scanners()
    assert found == {"test.ep.dup": s2}
    assert "overrides another entry-point scanner" in caplog.text
