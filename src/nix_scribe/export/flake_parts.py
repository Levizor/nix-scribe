from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from nix_scribe.export.ast import (
    AttrSetNode,
    BindingNode,
    EmptyLineNode,
    LambdaNode,
    NixNode,
)
from nix_scribe.export.classic import _component_stem
from nix_scribe.export.exporter import ExportOptions
from nix_scribe.export.expr import (
    CallExpr,
    InlineComment,
    RawExpr,
    nix_call,
    nix_raw,
    nix_with_expr,
)
from nix_scribe.export.file_tree import FileTree
from nix_scribe.export.flake import (
    DEFAULT_HOSTNAME,
    DEFAULT_NIXPKGS_CHANNEL,
    DEFAULT_SYSTEM,
)
from nix_scribe.export.folder import NixAttrFolder
from nix_scribe.export.ir import (
    OptionPath,
    SystemConfiguration,
    format_option_path,
    format_segment,
    parse_option_path,
)
from nix_scribe.export.renderer import NixRenderer

DEFAULT_MODULE_NAMESPACE = "nixosModules"
_UNSAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_tree_segment(name: str, fallback: str = "module") -> str:
    """Sanitizes a filename/directory stem so import-tree never skips or rejects it."""
    cleaned = _UNSAFE_FILENAME_RE.sub("-", name).strip(".")
    if not cleaned:
        cleaned = fallback
    if cleaned.startswith("_"):
        cleaned = f"mod-{cleaned.lstrip('_') or fallback}"
    return cleaned


def _unique_name(base: str, used: set[str]) -> str:
    if base not in used:
        used.add(base)
        return base
    suffix = 2
    candidate = f"{base}-{suffix}"
    while candidate in used:
        suffix += 1
        candidate = f"{base}-{suffix}"
    used.add(candidate)
    return candidate


def _unique_aspect_name(
    component_key: str,
    used: set[str],
    colliding_leaves: frozenset[str] = frozenset(),
) -> str:
    """Derives a globally unique flake.nixosModules.<aspect> attribute name.

    Unique leaves stay short (e.g. 'grub'), while colliding leaves qualify all
    participating components consistently regardless of iteration order
    (e.g. 'programs-ssh' and 'services-ssh').
    """
    leaf = component_key.split(".")[-1]
    if leaf not in colliding_leaves and leaf not in used:
        used.add(leaf)
        return leaf

    full = component_key.replace(".", "-")
    return _unique_name(full, used)


def _aspect_ref(aspect: str, namespace: OptionPath) -> RawExpr:
    """Formats an aspect reference for use inside `with self.<namespace>; [ ... ]`."""
    formatted = format_segment(aspect)
    if formatted == aspect:
        return nix_raw(aspect)
    ns_path = format_option_path(namespace)
    return nix_raw(f"self.{ns_path}.{formatted}")


class FlakePartsExporter:
    """Exports a SystemConfiguration to a dendritic flake-parts repository.

    Emits flake.nix using flake-parts + import-tree, one aspect file per component
    under modules/<category>/<component>.nix, companion assets co-located with their
    aspect module, and a host composition file under modules/hosts/<hostname>.nix.
    """

    name = "flake-parts"
    description = "Dendritic flake-parts repository (flake.nix + modules/)"

    def __init__(
        self,
        *,
        nixpkgs_channel: str = DEFAULT_NIXPKGS_CHANNEL,
        default_hostname: str = DEFAULT_HOSTNAME,
        module_namespace: str | OptionPath = DEFAULT_MODULE_NAMESPACE,
    ) -> None:
        self.nixpkgs_channel = nixpkgs_channel
        self.default_hostname = default_hostname
        ns = (
            parse_option_path(module_namespace)
            if isinstance(module_namespace, str)
            else tuple(module_namespace)
        )
        if not ns:
            raise ValueError("module_namespace must not be empty.")
        self.module_namespace: OptionPath = ns

    def export(
        self,
        config: SystemConfiguration,
        options: ExportOptions | None = None,
    ) -> FileTree:
        """Translates SystemConfiguration into a dendritic flake-parts FileTree."""
        opts = options or ExportOptions()
        renderer = NixRenderer(opts)
        folder = NixAttrFolder()
        tree = FileTree()

        hostname = (config.metadata.hostname or "").strip() or self.default_hostname
        system = (config.metadata.system or "").strip() or DEFAULT_SYSTEM

        used_categories: set[str] = {"hosts"}
        used_aspects: set[str] = set()
        emitted_aspects: list[str] = []

        # Pre-count leaves across all emitted components so collisions qualify both sides.
        leaf_counts: dict[str, int] = {}
        categories_map = config.by_category()
        for cat_cfg in categories_map.values():
            for comp_key, comp_cfg in cat_cfg.by_component().items():
                if comp_cfg.options:
                    leaf = comp_key.split(".")[-1]
                    leaf_counts[leaf] = leaf_counts.get(leaf, 0) + 1
        colliding_leaves = frozenset(
            leaf for leaf, count in leaf_counts.items() if count > 1
        )

        for category, cat_cfg in categories_map.items():
            cat_dir = _unique_name(
                _safe_tree_segment(category, fallback="default"),
                used_categories,
            )
            used_stems: set[str] = set()

            for comp_key, comp_cfg in cat_cfg.by_component().items():
                if comp_cfg.options:
                    raw_stem = _component_stem(category, comp_key, used_stems)
                    stem = _safe_tree_segment(raw_stem, fallback="aspect")
                    if stem != raw_stem:
                        stem = _unique_name(stem, used_stems)
                    aspect_name = _unique_aspect_name(
                        comp_key, used_aspects, colliding_leaves
                    )

                    aspect_nix = self._render_aspect_file(
                        comp_cfg,
                        aspect_name=aspect_name,
                        comp_key=comp_key,
                        folder=folder,
                        renderer=renderer,
                        flat=opts.flat,
                    )
                    tree.add(Path("modules") / cat_dir / f"{stem}.nix", aspect_nix)
                    emitted_aspects.append(aspect_name)

                for asset in comp_cfg.all_assets():
                    tree.add_asset(asset, directory=Path("modules") / cat_dir)

        host_stem = _safe_tree_segment(hostname, fallback=self.default_hostname)
        host_nix = self._render_host_file(
            hostname=hostname,
            system=system,
            aspects=emitted_aspects,
            renderer=renderer,
        )
        tree.add(Path("modules") / "hosts" / f"{host_stem}.nix", host_nix)

        flake_nix = self._render_flake_nix(
            hostname=hostname,
            system=system,
            renderer=renderer,
        )
        tree.add("flake.nix", flake_nix)
        return tree

    def _render_aspect_file(
        self,
        comp_cfg: SystemConfiguration,
        *,
        aspect_name: str,
        comp_key: str,
        folder: NixAttrFolder,
        renderer: NixRenderer,
        flat: bool,
    ) -> str:
        body_nodes = folder.fold_configuration(
            comp_cfg,
            flat=flat,
            include_source_headers=False,
        )
        inner_args = tuple(sorted(comp_cfg.all_arguments()))
        inner_lambda = LambdaNode(
            params=inner_args,
            body=AttrSetNode(body_nodes),
            ellipsis=True,
        )

        description = comp_cfg.sources.get(comp_key, "")
        outer_nodes: list[NixNode] = [
            BindingNode(
                path=("flake", *self.module_namespace, aspect_name),
                value=inner_lambda,
            )
        ]
        return renderer.render_module(
            outer_nodes,
            description=description,
            always_function=True,
        )

    def _render_host_file(
        self,
        *,
        hostname: str,
        system: str,
        aspects: list[str],
        renderer: NixRenderer,
    ) -> str:
        ns_path = format_option_path(self.module_namespace)
        modules_list: list[Any] = [
            InlineComment(
                "Include your generated hardware configuration (prefix with '_' so import-tree ignores it):"
            ),
            InlineComment("./_hardware-configuration.nix"),
            *[_aspect_ref(aspect, self.module_namespace) for aspect in aspects],
        ]
        modules_value: Any = (
            nix_with_expr(f"self.{ns_path}", modules_list) if aspects else modules_list
        )

        nixos_system_call = CallExpr(
            func="inputs.nixpkgs.lib.nixosSystem",
            args=(
                AttrSetNode(
                    (
                        BindingNode(path=("system",), value=system),
                        BindingNode(path=("modules",), value=modules_value),
                    )
                ),
            ),
        )

        host_nodes: list[NixNode] = [
            BindingNode(
                path=("flake", "nixosConfigurations", hostname),
                value=nixos_system_call,
            )
        ]
        return renderer.render_module(
            host_nodes,
            description=f"Host composition for {hostname}",
            arguments=("inputs", "self"),
            always_function=True,
        )

    def _render_flake_nix(
        self,
        *,
        hostname: str,
        system: str,
        renderer: NixRenderer,
    ) -> str:
        flake_imports: list[Any] = []
        if self.module_namespace[0] == "modules":
            flake_imports.append(nix_raw("inputs.flake-parts.flakeModules.modules"))
        flake_imports.append(nix_call("inputs.import-tree", nix_raw("./modules")))

        mk_flake_call = CallExpr(
            func="flake-parts.lib.mkFlake",
            args=(
                nix_raw("{ inherit inputs; }"),
                AttrSetNode(
                    (
                        BindingNode(path=("systems",), value=[system]),
                        BindingNode(path=("imports",), value=flake_imports),
                    )
                ),
            ),
        )

        flake_nodes: list[NixNode] = [
            BindingNode(
                path=("description",),
                value=f"NixOS dendritic flake-parts configuration for {hostname}",
            ),
            EmptyLineNode(),
            BindingNode(
                path=("inputs",),
                value=AttrSetNode(
                    (
                        BindingNode(
                            path=("nixpkgs", "url"),
                            value=f"github:NixOS/nixpkgs/{self.nixpkgs_channel}",
                        ),
                        BindingNode(
                            path=("flake-parts", "url"),
                            value="github:hercules-ci/flake-parts",
                        ),
                        BindingNode(
                            path=("import-tree", "url"),
                            value="github:vic/import-tree",
                        ),
                    )
                ),
            ),
            EmptyLineNode(),
            BindingNode(
                path=("outputs",),
                value=LambdaNode(
                    params=("flake-parts",),
                    body=mk_flake_call,
                    ellipsis=True,
                    at_name="inputs",
                ),
            ),
        ]

        return renderer.render_module(
            flake_nodes,
            description="Generated by nix-scribe",
        )
