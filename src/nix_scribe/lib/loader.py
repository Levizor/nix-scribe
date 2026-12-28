"""Discover and load scanner modules, directory plugins, and entry points.

File and directory plugins are isolated under hashed synthetic packages so
relative imports work without mutating `sys.path`, colliding with stdlib names,
or reloading already-imported modules. Real `__init__.py` packages are loaded
before siblings so namespace stubs never shadow them. Ownership tracking keeps
each loader scoped to scanners defined within its own target (including helpers
in the same package) while ignoring scanners merely re-exported from elsewhere.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.metadata
import importlib.util
import logging
import pkgutil
import sys
import types
from pathlib import Path

from nix_scribe.lib.registry import Scanner, capture_created_scanners

logger = logging.getLogger(__name__)

SCANNER_ENTRY_POINT_GROUP = "nix_scribe.scanners"

# Remember scanners created when each module was first imported so repeated
# discover() calls stay scoped without re-executing modules or picking up re-exports.
_MODULE_SCANNERS: dict[str, list[Scanner]] = {}


class PluginLoadError(RuntimeError):
    """Raised when a scanner plugin file, directory, package, or entry point fails to load."""


def _plugin_digest(root: Path) -> str:
    return hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()[:12]


def _owner_matches(
    scanner: Scanner, module_name: str, *, scope_prefix: str | None = None
) -> bool:
    """Return True if scanner belongs to module_name or its plugin/package scope.

    Matching scope_prefix preserves scanners constructed via helper factories
    inside the same plugin directory or package, while excluding foreign
    scanners that were only imported and re-exported.
    """
    owner = scanner.owner_module
    if owner is None:
        return False
    if owner == module_name:
        return True
    if scope_prefix is not None and (
        owner == scope_prefix or owner.startswith(f"{scope_prefix}.")
    ):
        return True
    return False


def _module_name_for(root_name: str, root_dir: Path, module_file: Path) -> str:
    rel = module_file.relative_to(root_dir)
    if module_file.name == "__init__.py":
        parts = rel.parts[:-1]
    else:
        parts = (*rel.parts[:-1], module_file.stem)
    if not parts:
        return root_name
    return f"{root_name}.{'.'.join(parts)}"


def _ensure_namespace_package(name: str, directory: Path) -> None:
    if name in sys.modules:
        return
    pkg = types.ModuleType(name)
    pkg.__package__ = name
    pkg.__path__ = [str(directory)]
    sys.modules[name] = pkg


def _ensure_synthetic_parents(root_name: str, root_dir: Path, module_file: Path) -> str:
    """Register namespace stubs for parent dirs without __init__.py; return module name."""
    rel = module_file.relative_to(root_dir)
    parent_parts = rel.parts[:-1]

    if not (root_dir / "__init__.py").is_file():
        _ensure_namespace_package(root_name, root_dir)

    current_name = root_name
    current_dir = root_dir
    for part in parent_parts:
        current_name = f"{current_name}.{part}"
        current_dir = current_dir / part
        if not (current_dir / "__init__.py").is_file():
            _ensure_namespace_package(current_name, current_dir)

    return _module_name_for(root_name, root_dir, module_file)


def _filter_ready_scanners(scanners: list[Scanner]) -> dict[str, Scanner]:
    found: dict[str, Scanner] = {}
    for scanner in scanners:
        if not scanner.scan:
            logger.warning("Scanner '%s' skipped: No scan function.", scanner.name)
            continue
        found[scanner.name] = scanner
        logger.debug("Successfully loaded scanner '%s'", scanner.name)
    return found


def _should_skip_plugin_file(py_file: Path, root: Path) -> bool:
    rel_parts = py_file.relative_to(root).parts
    if "__pycache__" in rel_parts or any(part.startswith(".") for part in rel_parts):
        return True
    name = py_file.name
    return (
        "tests" in rel_parts[:-1]
        or name.startswith("test_")
        or name.endswith("_test.py")
    )


def _collect_module_scanners(module: types.ModuleType) -> dict[str, Scanner]:
    owned = _MODULE_SCANNERS.get(module.__name__)
    if owned is not None:
        return _filter_ready_scanners(owned)
    fallback = [
        v
        for v in vars(module).values()
        if isinstance(v, Scanner) and v.owner_module == module.__name__
    ]
    return _filter_ready_scanners(fallback)


def _import_module_with_capture(
    module_name: str, *, scope_prefix: str | None = None
) -> list[Scanner]:
    if module_name in _MODULE_SCANNERS:
        return _MODULE_SCANNERS[module_name]
    if module_name in sys.modules:
        module = sys.modules[module_name]
        # Module was imported directly before discovery; filter by ownership
        # instead of re-executing or pulling in re-exported scanners.
        owned = [
            v
            for v in vars(module).values()
            if isinstance(v, Scanner)
            and _owner_matches(v, module_name, scope_prefix=scope_prefix)
        ]
        _MODULE_SCANNERS[module_name] = owned
        return owned
    try:
        with capture_created_scanners() as created:
            importlib.import_module(module_name)
    except Exception as exc:
        raise PluginLoadError(f"Failed to load scanner '{module_name}': {exc}") from exc
    owned = [
        s for s in created if _owner_matches(s, module_name, scope_prefix=scope_prefix)
    ]
    _MODULE_SCANNERS[module_name] = owned
    return owned


def _record_entry_point_scanner(
    discovered: dict[str, Scanner], ep_name: str, key: str, scanner: Scanner
) -> None:
    if key in discovered:
        logger.warning(
            "Entry-point scanner '%s' from '%s' overrides another entry-point scanner.",
            key,
            ep_name,
        )
    discovered[key] = scanner


def discover_entry_point_scanners(
    group: str = SCANNER_ENTRY_POINT_GROUP,
) -> dict[str, Scanner]:
    """Load scanners exposed via Python packaging entry points.

    Entry points registered under ``nix_scribe.scanners`` may resolve to:
    - a single ``Scanner`` instance,
    - a Python module containing owned ``Scanner`` definitions,
    - a ``dict[str, Scanner]`` mapping scanner names to instances (keys must
      match ``scanner.name``), or
    - a zero-arg factory callable returning any of the above.

    Example ``pyproject.toml``::

        [project.entry-points."nix_scribe.scanners"]
        my_scanner = "my_plugin:scanner"
        my_pack = "my_plugin:get_scanners"

    Scanners without a registered scan function are skipped with a warning.
    Invalid targets, mismatched mapping keys, or load/factory exceptions raise
    ``PluginLoadError``. Name collisions log a warning and last entry wins.
    """
    discovered: dict[str, Scanner] = {}
    for ep in importlib.metadata.entry_points(group=group):
        try:
            loaded = ep.load()
            if callable(loaded) and not isinstance(loaded, Scanner):
                loaded = loaded()
        except Exception as exc:
            raise PluginLoadError(
                f"Failed to load entry point '{ep.name}' ({ep.value}): {exc}"
            ) from exc

        if isinstance(loaded, Scanner):
            if not loaded.scan:
                logger.warning("Scanner '%s' skipped: No scan function.", loaded.name)
                continue
            _record_entry_point_scanner(discovered, ep.name, loaded.name, loaded)
        elif isinstance(loaded, types.ModuleType):
            for name, scanner in _collect_module_scanners(loaded).items():
                _record_entry_point_scanner(discovered, ep.name, name, scanner)
        elif isinstance(loaded, dict):
            for key, value in loaded.items():
                if not isinstance(key, str) or not isinstance(value, Scanner):
                    raise PluginLoadError(
                        f"Entry point '{ep.name}' returned invalid mapping entry {key!r}: {value!r}"
                    )
                if key != value.name:
                    raise PluginLoadError(
                        f"Entry point '{ep.name}' mapping key '{key}' does not match scanner name '{value.name}'"
                    )
                if not value.scan:
                    logger.warning(
                        "Scanner '%s' skipped: No scan function.", value.name
                    )
                    continue
                _record_entry_point_scanner(discovered, ep.name, key, value)
        else:
            raise PluginLoadError(
                f"Entry point '{ep.name}' must resolve to a Scanner, module, mapping of Scanners, or factory callable"
            )
    return discovered


class ScannerLoader:
    def __init__(
        self,
        scanners_package: str | None = "nix_scribe.scanners",
        path: Path | None = None,
    ):
        self.scanners_package = scanners_package
        self.package_paths: list[Path] = []
        self.package_path: Path | None = None

        if path is not None:
            resolved = Path(path)
            if not resolved.exists():
                raise FileNotFoundError(f"Plugin path does not exist: '{resolved}'")
            self.package_path = resolved
            self.package_paths = [resolved]
        elif scanners_package:
            spec = importlib.util.find_spec(scanners_package)
            if spec is None:
                raise ImportError(f"Could not find package {scanners_package}")
            if spec.submodule_search_locations:
                self.package_paths = [Path(p) for p in spec.submodule_search_locations]
                self.package_path = self.package_paths[0]
            elif spec.origin and spec.origin != "built-in":
                origin_path = Path(spec.origin)
                self.package_path = origin_path
                self.package_paths = [origin_path]
            else:
                raise ImportError(
                    f"Package '{scanners_package}' has no discoverable source locations"
                )

    def discover(self) -> dict[str, Scanner]:
        """Load scanners from this loader's target only and return them keyed by name."""
        created: list[Scanner] = []
        for scanners in self._load_scanners():
            created.extend(scanners)
        return _filter_ready_scanners(created)

    def _load_file(
        self, file_path: Path, *, root_name: str, root_dir: Path | None = None
    ) -> list[Scanner]:
        if root_dir is not None:
            module_name = _ensure_synthetic_parents(root_name, root_dir, file_path)
            is_pkg_init = file_path.name == "__init__.py"
            scope_prefix: str | None = root_name
        else:
            module_name = f"{root_name}.{file_path.stem}"
            is_pkg_init = False
            scope_prefix = None

        if module_name in _MODULE_SCANNERS:
            return _MODULE_SCANNERS[module_name]
        if module_name in sys.modules:
            # Already imported by an earlier sibling plugin file; avoid re-executing it.
            module = sys.modules[module_name]
            owned = [
                v
                for v in vars(module).values()
                if isinstance(v, Scanner)
                and _owner_matches(v, module_name, scope_prefix=scope_prefix)
            ]
            _MODULE_SCANNERS[module_name] = owned
            return owned

        kwargs: dict[str, object] = {}
        if is_pkg_init:
            kwargs["submodule_search_locations"] = [str(file_path.parent)]
        spec = importlib.util.spec_from_file_location(module_name, file_path, **kwargs)
        if spec is None or spec.loader is None:
            raise PluginLoadError(f"Failed to create import spec for '{file_path}'")

        module = importlib.util.module_from_spec(spec)
        if is_pkg_init:
            module.__package__ = module_name
            module.__path__ = [str(file_path.parent)]
        sys.modules[module_name] = module
        try:
            with capture_created_scanners() as created:
                spec.loader.exec_module(module)
        except Exception as exc:
            sys.modules.pop(module_name, None)
            raise PluginLoadError(
                f"Failed to load scanner file '{file_path}': {exc}"
            ) from exc

        owned = [
            s
            for s in created
            if _owner_matches(s, module_name, scope_prefix=scope_prefix)
        ]
        _MODULE_SCANNERS[module_name] = owned
        return owned

    def _load_scanners(self) -> list[list[Scanner]]:
        if not self.package_paths:
            return []

        results: list[list[Scanner]] = []

        # Explicit filesystem plugin path: isolate under a synthetic package so relative
        # imports work without mutating sys.path.
        if self.scanners_package is None:
            for target in self.package_paths:
                root_name = f"_nix_scribe_plugin_{_plugin_digest(target)}"
                if target.is_file():
                    if target.suffix == ".py":
                        results.append(self._load_file(target, root_name=root_name))
                elif target.is_dir():
                    py_files = sorted(
                        (
                            p
                            for p in target.rglob("*.py")
                            if not _should_skip_plugin_file(p, target)
                        ),
                        key=lambda p: (
                            len(p.relative_to(target).parts),
                            p.name != "__init__.py",
                            p.as_posix(),
                        ),
                    )
                    # Register real __init__.py packages before siblings that may import them.
                    init_files = [p for p in py_files if p.name == "__init__.py"]
                    other_files = [p for p in py_files if p.name != "__init__.py"]
                    for py_file in (*init_files, *other_files):
                        results.append(
                            self._load_file(
                                py_file, root_name=root_name, root_dir=target
                            )
                        )
            return results

        prefix = f"{self.scanners_package}."
        search_dirs: list[str] = []
        for target in self.package_paths:
            if target.is_file():
                results.append(
                    _import_module_with_capture(
                        self.scanners_package, scope_prefix=self.scanners_package
                    )
                )
            else:
                search_dirs.append(str(target))

        if search_dirs:
            for info in pkgutil.walk_packages(search_dirs, prefix):
                if info.ispkg:
                    continue
                results.append(
                    _import_module_with_capture(
                        info.name, scope_prefix=self.scanners_package
                    )
                )

        return results
