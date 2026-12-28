from __future__ import annotations

import inspect
from collections.abc import Mapping
from dataclasses import MISSING, Field, dataclass, field, fields
from types import MappingProxyType
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    Self,
    cast,
    dataclass_transform,
    get_origin,
)

from nix_scribe.export.expr import (
    AnnotatedExpr,
    CallExpr,
    WithExpr,
    collect_expr_assets,
)
from nix_scribe.export.ir import UNSET
from nix_scribe.lib.asset import Asset
from nix_scribe.lib.claims import Claim, PackageClaim

if TYPE_CHECKING:
    from nix_scribe.export.ir import SystemConfiguration

ClaimLike = str | Claim


@dataclass(frozen=True, slots=True)
class OptionMetadata:
    # NixOS option path override. Defaults to field name.
    path: str | None = None
    # Static comment rendered above the option in the generated Nix file.
    comment: str | None = None
    # Package attribute names or typed resource claims active with this option.
    claims: set[ClaimLike] = field(default_factory=set)
    # Nix function arguments (e.g. 'pkgs') required when this option is active.
    arguments: set[str] = field(default_factory=set)
    # Emits option at top level instead of under the schema prefix.
    root: bool = False
    # Inlines dictionary fields directly under the parent prefix.
    inline: bool = False
    # Upstream NixOS default value (or nested dict of leaf defaults) for post-scan filtering.
    nix_default: Any = UNSET
    # Marks secret-bearing options (e.g. password hashes) for post-scan --secrets handling.
    secret: bool = False


_DEFAULT_OPTION_METADATA = OptionMetadata()


def get_option_metadata(f: Field[Any]) -> OptionMetadata:
    """Retrieves OptionMetadata from a dataclass field, falling back to defaults."""
    return f.metadata.get("nix_option", _DEFAULT_OPTION_METADATA)


def option(
    path: str | None = None,
    *,
    comment: str | None = None,
    claims: set[ClaimLike] | frozenset[ClaimLike] | None = None,
    arguments: set[str] | None = None,
    root: bool = False,
    inline: bool = False,
    nix_default: Any = UNSET,
    secret: bool = False,
    **kwargs: Any,
) -> Any:
    """Declares a NixModule field with Nix option metadata."""
    metadata = dict(kwargs.pop("metadata", {}))
    metadata["nix_option"] = OptionMetadata(
        path=path,
        comment=comment,
        claims=set(claims) if claims else set(),
        arguments=set(arguments) if arguments else set(),
        root=root,
        inline=inline,
        nix_default=nix_default,
        secret=secret,
    )
    return field(default=None, metadata=metadata, **kwargs)


def _infer_default_from_annotation(ann: Any) -> tuple[Any, Any]:
    """Returns (default, default_factory) inferred from a field's type annotation."""
    origin = get_origin(ann)
    if origin is list or ann is list:
        return MISSING, list
    if origin is dict or ann is dict:
        return MISSING, dict
    if origin is set or ann is set:
        return MISSING, set

    if isinstance(ann, str):
        stripped = ann.strip()
        if "|" not in stripped and not stripped.startswith(("Optional[", "Union[")):
            if stripped == "list" or stripped.startswith("list["):
                return MISSING, list
            if stripped == "dict" or stripped.startswith("dict["):
                return MISSING, dict
            if stripped == "set" or stripped.startswith("set["):
                return MISSING, set

    return None, MISSING


def is_configured(f: Field[Any], instance: NixModule) -> bool:
    """Determines whether a field object has been configured on a module instance.

    None and empty collections are unconfigured (omitted).
    """
    return instance.is_configured(f)


def _unwrap_annotated(val: Any) -> Any:
    if isinstance(val, AnnotatedExpr) and not val.inline:
        return val.value
    return val


def _freeze_value(val: Any) -> Any:
    """Recursively converts mutable containers and child NixModules into read-only views."""
    if isinstance(val, NixModule):
        return val.freeze()
    if isinstance(val, AnnotatedExpr):
        return AnnotatedExpr(
            _freeze_value(val.value),
            val.comment,
            inline=val.inline,
            commented=val.commented,
        )
    if isinstance(val, WithExpr):
        return WithExpr(val.scope, _freeze_value(val.body))
    if isinstance(val, CallExpr):
        return CallExpr(val.func, tuple(_freeze_value(a) for a in val.args))
    if isinstance(val, Mapping):
        return MappingProxyType({k: _freeze_value(v) for k, v in val.items()})
    if isinstance(val, (list, tuple)):
        return tuple(_freeze_value(item) for item in val)
    if isinstance(val, (set, frozenset)):
        return frozenset(_freeze_value(item) for item in val)
    return val


def _collect_submodules(val: Any) -> list[NixModule]:
    """Recursively extracts all active child NixModule instances from an option value."""
    unwrapped = _unwrap_annotated(val)
    if unwrapped is not val:
        return _collect_submodules(unwrapped)
    if isinstance(val, NixModule):
        return [val]
    if isinstance(val, Mapping):
        submodules = []
        for v in val.values():
            submodules.extend(_collect_submodules(v))
        return submodules
    if isinstance(val, (list, tuple, set, frozenset)):
        submodules = []
        for item in val:
            submodules.extend(_collect_submodules(item))
        return submodules
    return []


@dataclass_transform()
class NixModule:
    """Recursive declarative schema mapping host state to Nix module options."""

    _declared_claims: ClassVar[frozenset[ClaimLike]] = frozenset()
    _declared_arguments: ClassVar[frozenset[str]] = frozenset()
    prefix: ClassVar[str | None] = None

    def __init_subclass__(
        cls,
        *,
        claims: set[ClaimLike] | frozenset[ClaimLike] | None = None,
        arguments: set[str] | frozenset[str] | None = None,
        prefix: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init_subclass__(**kwargs)
        if claims is not None:
            cls._declared_claims = frozenset(cls._declared_claims) | frozenset(claims)
        if arguments is not None:
            cls._declared_arguments = frozenset(cls._declared_arguments) | frozenset(
                arguments
            )
        if prefix is not None:
            cls.prefix = prefix

        annotations = inspect.get_annotations(cls)
        for field_name, ann in annotations.items():
            val = cls.__dict__.get(field_name, MISSING)
            if isinstance(val, Field):
                inferred_default, inferred_factory = _infer_default_from_annotation(ann)
                if val.default is None and inferred_factory is not MISSING:
                    val.default = MISSING
                    val.default_factory = inferred_factory

        has_explicit_doc = bool(cls.__dict__.get("__doc__"))
        if "__dataclass_fields__" not in cls.__dict__:
            dataclass(cls)
        if not has_explicit_doc:
            cls.__doc__ = None

    @property
    def _fields(self) -> tuple[Field[Any], ...]:
        """Returns the dataclass fields of this module instance."""
        return fields(cast(Any, self))

    @property
    def is_frozen(self) -> bool:
        """True once freeze() has made this module instance read-only."""
        return bool(getattr(self, "_frozen", False))

    def _check_mutable(self) -> None:
        if self.is_frozen:
            raise AttributeError(f"{type(self).__name__} instance is read-only")

    def __setattr__(self, name: str, value: Any) -> None:
        self._check_mutable()
        super().__setattr__(name, value)

    def __delattr__(self, name: str) -> None:
        self._check_mutable()
        super().__delattr__(name)

    def freeze(self) -> Self:
        """Recursively makes this module and its nested containers read-only."""
        if self.is_frozen:
            return self
        for f in self._fields:
            object.__setattr__(self, f.name, _freeze_value(getattr(self, f.name)))
        object.__setattr__(self, "_frozen", True)
        return self

    def add_asset(self, asset: Asset) -> None:
        """Registers a file asset with this module."""
        self._check_mutable()
        assets: set[Asset] | None = getattr(self, "_registered_assets", None)
        if assets is None:
            assets = set()
            object.__setattr__(self, "_registered_assets", assets)
        assets.add(asset)

    def add_argument(self, *args: str) -> None:
        """Registers Nix function arguments (e.g. 'pkgs', 'lib') required by this module."""
        self._check_mutable()
        extra: set[str] | None = getattr(self, "_extra_arguments", None)
        if extra is None:
            extra = set()
            object.__setattr__(self, "_extra_arguments", extra)
        extra.update(args)

    def claim(self, *items: ClaimLike) -> None:
        """Registers additional runtime package or resource claims on this module instance."""
        self._check_mutable()
        extra: set[ClaimLike] | None = getattr(self, "_extra_claims", None)
        if extra is None:
            extra = set()
            object.__setattr__(self, "_extra_claims", extra)
        extra.update(items)

    def is_configured(self, field: Field[Any] | str) -> bool:
        """Determines whether a field has been configured on this module instance."""
        name = field.name if isinstance(field, Field) else field
        raw_val = getattr(self, name)
        val = _unwrap_annotated(raw_val)
        if val is None:
            return False
        if isinstance(val, (list, tuple, set, frozenset, Mapping)) and len(val) == 0:
            return False
        return True

    def configured_fields(self) -> list[tuple[Field[Any], Any]]:
        """Returns configured fields and their unwrapped values."""
        configured: list[tuple[Field[Any], Any]] = []
        for f in self._fields:
            if self.is_configured(f):
                raw_val = getattr(self, f.name)
                val = _unwrap_annotated(raw_val)
                configured.append((f, val))
        return configured

    def resolve_claims(self) -> set[ClaimLike]:
        """Recursively resolves active package and resource claims from self and active submodules."""
        active_claims: set[ClaimLike] = set(self._declared_claims)
        extra: set[ClaimLike] | None = getattr(self, "_extra_claims", None)
        if extra:
            active_claims.update(extra)

        for f, val in self.configured_fields():
            meta = get_option_metadata(f)
            if meta.claims and val is not False:
                active_claims.update(meta.claims)

            for sub in _collect_submodules(val):
                active_claims.update(sub.resolve_claims())

        return active_claims

    def resolve_package_claims(self) -> set[str]:
        """Returns package attribute names from both str sugar and PackageClaim entries."""
        return {
            c.attribute if isinstance(c, PackageClaim) else c
            for c in self.resolve_claims()
            if isinstance(c, (str, PackageClaim))
        }

    def resolve_typed_claims(self) -> set[Claim]:
        """Returns all active claims normalized to Claim instances (str -> PackageClaim)."""
        return {
            PackageClaim(c) if isinstance(c, str) else c for c in self.resolve_claims()
        }

    def resolve_assets(self) -> set[Asset]:
        """Recursively collects explicitly registered assets from self and active submodules."""
        collected: set[Asset] = set(getattr(self, "_registered_assets", set()))
        for _, val in self.configured_fields():
            collected.update(collect_expr_assets(val))
            for sub in _collect_submodules(val):
                collected.update(sub.resolve_assets())
        return collected

    def to_dict(self) -> dict[str, Any]:
        """Serializes active module options into a plain dictionary."""
        from nix_scribe.lib.emitter import emit_dict

        return emit_dict(cast(Any, self))

    def to_config(
        self,
        source: str = "",
        description: str = "",
        prefix: str | None = None,
    ) -> SystemConfiguration:
        """Compiles this NixModule into a single-module SystemConfiguration."""
        from nix_scribe.lib.emitter import emit_config

        return emit_config(
            cast(Any, self),
            source=source,
            description=description,
            prefix=prefix,
        )
