"""Lightweight type-based dependency injection for scanner callables."""

from __future__ import annotations

import inspect
import types
import typing
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Union, get_args, get_origin


def _unwrap_optional(ann: Any) -> Any:
    """Unwraps ``T | None`` and ``Optional[T]`` to ``T`` when possible."""
    origin = get_origin(ann)
    if origin is Union or origin is types.UnionType:
        non_none = [arg for arg in get_args(ann) if arg is not type(None)]
        if len(non_none) == 1:
            return non_none[0]
    return ann


def _resolve_param_hints(func: Callable[..., Any]) -> dict[str, Any]:
    """Resolves parameter annotations individually without evaluating return.

    Resolving per parameter prevents one unresolvable optional annotation (e.g.
    a TYPE_CHECKING-only or local helper type) from hiding valid hints on the
    remaining parameters.
    """
    sig = inspect.signature(func)
    raw_annotations = getattr(func, "__annotations__", None)
    globalns = getattr(func, "__globals__", {})
    hints: dict[str, Any] = {}

    for name, param in sig.parameters.items():
        if name == "return":
            continue
        raw = (
            raw_annotations[name]
            if isinstance(raw_annotations, dict) and name in raw_annotations
            else param.annotation
        )
        if raw is inspect.Parameter.empty:
            continue
        holder = types.SimpleNamespace(__annotations__={name: raw})
        try:
            resolved = typing.get_type_hints(holder, globalns=globalns)
            hints[name] = resolved[name]
        except (NameError, TypeError):
            hints[name] = raw

    return hints


@dataclass(frozen=True, slots=True)
class DependencyParam:
    """Analyzed parameter entry for a scanner callable."""

    name: str
    target_type: type[Any] | None
    has_default: bool
    positional_only: bool


@dataclass(frozen=True, slots=True)
class ScannerSignature:
    """Pre-analyzed callable signature ready for repeated binding per scan run."""

    params: tuple[DependencyParam, ...]

    @property
    def requested_types(self) -> frozenset[type[Any]]:
        """Set of resolved dependency types declared by this callable."""
        return frozenset(
            p.target_type for p in self.params if p.target_type is not None
        )

    def bind(
        self, providers: Mapping[type[Any], Any]
    ) -> tuple[list[Any], dict[str, Any]]:
        """Resolves ``(positional_args, keyword_args)`` from a type-indexed provider map."""
        pos_args: list[Any] = []
        kw_args: dict[str, Any] = {}

        for param in self.params:
            if param.target_type is not None and param.target_type in providers:
                value = providers[param.target_type]
            elif param.has_default:
                continue
            else:
                expected = (
                    param.target_type.__name__
                    if param.target_type is not None
                    else "unannotated"
                )
                raise TypeError(
                    f"Cannot inject required parameter '{param.name}' "
                    f"(type: {expected}): no provider registered."
                )

            if param.positional_only:
                pos_args.append(value)
            else:
                kw_args[param.name] = value

        return pos_args, kw_args


def analyze_signature(
    func: Callable[..., Any],
    *,
    name_fallbacks: Mapping[str, type[Any]] | None = None,
) -> ScannerSignature:
    """Inspects a callable once at registration time to build a ``ScannerSignature``."""
    sig = inspect.signature(func)
    hints = _resolve_param_hints(func)
    params: list[DependencyParam] = []

    for name, param in sig.parameters.items():
        if param.kind in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        ):
            continue

        raw_ann = hints.get(name, param.annotation)
        target_type: type[Any] | None = None

        if raw_ann is not inspect.Parameter.empty:
            unwrapped = _unwrap_optional(raw_ann)
            if isinstance(unwrapped, type):
                target_type = unwrapped
        if target_type is None and name_fallbacks and name in name_fallbacks:
            target_type = name_fallbacks[name]

        params.append(
            DependencyParam(
                name=name,
                target_type=target_type,
                has_default=param.default is not inspect.Parameter.empty,
                positional_only=param.kind is inspect.Parameter.POSITIONAL_ONLY,
            )
        )

    return ScannerSignature(params=tuple(params))
