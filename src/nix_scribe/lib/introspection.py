from __future__ import annotations

import importlib
import importlib.util
import inspect
import types
import typing
from collections.abc import Sequence
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Union, get_args, get_origin

from nix_scribe.export.ir import format_segment, normalize_literal_segment
from nix_scribe.lib.claims import PackageClaim
from nix_scribe.lib.nix_module import UNSET, NixModule, get_option_metadata


@dataclass(frozen=True)
class ContractSpec:
    """Static metadata extracted from a NixModule contract class."""

    module_class: type[NixModule]
    prefix: str | None
    option_paths: list[str]
    package_claims: set[str]
    option_defaults: dict[str, Any] = field(default_factory=dict)


def _unwrap_optional(ann: Any) -> Any:
    """Unwraps Optional[T] / T | None to T when possible."""
    origin = get_origin(ann)
    if origin is Union or origin is types.UnionType:
        non_none = [arg for arg in get_args(ann) if arg is not type(None)]
        if len(non_none) == 1:
            return non_none[0]
    return ann


def _join_path(*parts: str) -> str:
    return ".".join(p for p in parts if p)


def _is_nix_module_class(obj: Any) -> bool:
    return isinstance(obj, type) and issubclass(obj, NixModule) and obj is not NixModule


def _extract_submodule(ann: Any) -> tuple[type[NixModule], str] | None:
    """Returns (submodule_cls, wildcard_segment) if annotation references a nested NixModule."""
    ann = _unwrap_optional(ann)
    if _is_nix_module_class(ann):
        return ann, ""

    origin = get_origin(ann)
    args = get_args(ann)

    if origin is dict and len(args) == 2:
        val_type = _unwrap_optional(args[1])
        if _is_nix_module_class(val_type):
            return val_type, "<name>"

    if origin in (list, set, tuple) and args:
        elem_type = _unwrap_optional(args[0])
        if _is_nix_module_class(elem_type):
            return elem_type, "*"

    return None


def _get_resolved_annotations(cls: type[Any]) -> dict[str, Any]:
    """Resolves type annotations for a class, falling back to raw annotations on failure."""
    try:
        return typing.get_type_hints(cls)
    except Exception:
        return inspect.get_annotations(cls, eval_str=False)


def _flatten_option_defaults(
    base_path: str,
    value: Any,
    out: dict[str, Any],
) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            seg = format_segment(normalize_literal_segment(str(k)))
            _flatten_option_defaults(_join_path(base_path, seg), v, out)
    elif base_path:
        out[base_path] = value


def _extract_package_claim(item: Any) -> str | None:
    if isinstance(item, str):
        return item
    if isinstance(item, PackageClaim):
        return item.attribute
    return None


def _collect_contract_details(
    mod_cls: type[NixModule],
    current_prefix: str,
    option_paths: list[str],
    package_claims: set[str],
    option_defaults: dict[str, Any],
) -> None:
    package_claims.update(
        name
        for c in mod_cls._declared_claims
        if (name := _extract_package_claim(c)) is not None
    )
    annotations = _get_resolved_annotations(mod_cls)

    for f in fields(typing.cast(Any, mod_cls)):
        meta = get_option_metadata(f)
        if meta.claims:
            package_claims.update(
                name
                for c in meta.claims
                if (name := _extract_package_claim(c)) is not None
            )

        nix_path = meta.path if meta.path is not None else f.name
        if meta.root:
            full_path = nix_path
        elif meta.inline or nix_path == "":
            full_path = current_prefix
        else:
            full_path = _join_path(current_prefix, nix_path)

        submodule = _extract_submodule(annotations.get(f.name))
        if submodule is not None:
            sub_cls, wildcard = submodule
            _collect_contract_details(
                sub_cls,
                _join_path(full_path, wildcard),
                option_paths,
                package_claims,
                option_defaults,
            )
        elif full_path:
            option_paths.append(full_path)
            if meta.nix_default is not UNSET:
                _flatten_option_defaults(full_path, meta.nix_default, option_defaults)


def inspect_contract(cls: type[NixModule]) -> ContractSpec:
    """Extracts declared NixOS option paths, defaults, and package claims from a NixModule class."""
    option_paths: list[str] = []
    package_claims: set[str] = set()
    option_defaults: dict[str, Any] = {}
    _collect_contract_details(
        cls, cls.prefix or "", option_paths, package_claims, option_defaults
    )
    return ContractSpec(
        module_class=cls,
        prefix=cls.prefix,
        option_paths=option_paths,
        package_claims=package_claims,
        option_defaults=option_defaults,
    )


def _is_root_contract(obj: Any, module_name: str) -> bool:
    return (
        _is_nix_module_class(obj)
        and obj.prefix is not None
        and obj.__module__ == module_name
    )


def discover_contracts(
    package_name: str = "nix_scribe.modules.nixos",
    *,
    paths: Sequence[Path | str] | None = None,
) -> list[type[NixModule]]:
    """Discovers root NixModule contract classes in the given package or specific files."""
    spec = importlib.util.find_spec(package_name)
    if not spec or not spec.submodule_search_locations:
        raise ImportError(f"Could not find package {package_name}")
    package_path = Path(spec.submodule_search_locations[0]).resolve()

    target_files = (
        [Path(p).resolve() for p in paths]
        if paths is not None
        else sorted(package_path.rglob("*.py"))
    )

    discovered: dict[str, type[NixModule]] = {}
    for py_file in target_files:
        if (
            py_file.name == "__init__.py"
            or "__pycache__" in py_file.parts
            or not py_file.is_file()
        ):
            continue
        rel_parts = py_file.relative_to(package_path).with_suffix("").parts
        mod = importlib.import_module(f"{package_name}.{'.'.join(rel_parts)}")
        for obj in vars(mod).values():
            if _is_root_contract(obj, mod.__name__):
                discovered[f"{obj.__module__}.{obj.__name__}"] = obj

    return [discovered[k] for k in sorted(discovered)]
