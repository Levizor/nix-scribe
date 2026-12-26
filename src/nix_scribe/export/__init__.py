from nix_scribe.export.ast import (
    AttrSetNode,
    BindingNode,
    CommentNode,
    EmptyLineNode,
    LambdaNode,
    NixNode,
)
from nix_scribe.export.classic import ClassicExporter
from nix_scribe.export.defaults import (
    DefaultsMode,
    filter_defaults,
)
from nix_scribe.export.exporter import (
    EXPORTER_REGISTRY,
    ConfigExporter,
    ExporterRegistry,
    ExportOptions,
    ModularizationLevel,
    UnknownExporterError,
    get_exporter,
    list_exporters,
    register_exporter,
    unregister_exporter,
)
from nix_scribe.export.expr import (
    AnnotatedExpr,
    CallExpr,
    InlineComment,
    NixExpr,
    RawExpr,
    WithExpr,
    collect_expr_assets,
    nix_annotated,
    nix_call,
    nix_raw,
    nix_with_expr,
)
from nix_scribe.export.file_tree import FileTree
from nix_scribe.export.flake import FlakeExporter
from nix_scribe.export.flake_parts import FlakePartsExporter
from nix_scribe.export.folder import NixAttrFolder
from nix_scribe.export.ir import (
    UNSET,
    AssetRecord,
    Conflict,
    OptionPath,
    OptionRecord,
    SystemConfiguration,
    SystemMetadata,
    format_option_path,
    format_segment,
    normalize_literal_segment,
    parse_option_path,
)
from nix_scribe.export.renderer import (
    AssetPathResolver,
    NixRenderer,
    escape_nix_string,
)
from nix_scribe.export.secrets import (
    SECRETS_HANDLER_REGISTRY,
    IncludeSecretsHandler,
    RedactSecretsHandler,
    SecretsHandler,
    SecretsHandlerRegistry,
    StripSecretsHandler,
    UnknownSecretsHandlerError,
    apply_secrets_handler,
    get_secrets_handler,
    list_secrets_handlers,
    register_secrets_handler,
    unregister_secrets_handler,
)

register_exporter(ClassicExporter())
register_exporter(FlakeExporter())
register_exporter(FlakePartsExporter())

register_secrets_handler(RedactSecretsHandler())
register_secrets_handler(StripSecretsHandler())
register_secrets_handler(IncludeSecretsHandler())

__all__ = [
    "EXPORTER_REGISTRY",
    "SECRETS_HANDLER_REGISTRY",
    "AnnotatedExpr",
    "AssetPathResolver",
    "AssetRecord",
    "AttrSetNode",
    "BindingNode",
    "CallExpr",
    "ClassicExporter",
    "CommentNode",
    "ConfigExporter",
    "Conflict",
    "DefaultsMode",
    "EmptyLineNode",
    "ExportOptions",
    "ExporterRegistry",
    "FileTree",
    "FlakeExporter",
    "FlakePartsExporter",
    "IncludeSecretsHandler",
    "InlineComment",
    "LambdaNode",
    "ModularizationLevel",
    "NixAttrFolder",
    "NixExpr",
    "NixNode",
    "NixRenderer",
    "OptionPath",
    "OptionRecord",
    "RawExpr",
    "RedactSecretsHandler",
    "SecretsHandler",
    "SecretsHandlerRegistry",
    "StripSecretsHandler",
    "SystemConfiguration",
    "SystemMetadata",
    "UNSET",
    "UnknownExporterError",
    "UnknownSecretsHandlerError",
    "WithExpr",
    "apply_secrets_handler",
    "collect_expr_assets",
    "escape_nix_string",
    "filter_defaults",
    "format_option_path",
    "format_segment",
    "get_exporter",
    "get_secrets_handler",
    "list_exporters",
    "list_secrets_handlers",
    "nix_annotated",
    "nix_call",
    "nix_raw",
    "nix_with_expr",
    "normalize_literal_segment",
    "parse_option_path",
    "register_exporter",
    "register_secrets_handler",
    "unregister_exporter",
    "unregister_secrets_handler",
]
