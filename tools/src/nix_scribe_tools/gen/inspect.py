from __future__ import annotations

import json
import re
from typing import Any

from nix_scribe_tools.gen.models import OptionSummary, PrefixInspection


def _extract_nix_value_text(raw: Any) -> str | None:
    """Extracts readable Nix text from options.json default/example values."""
    if raw is None:
        return None
    if isinstance(raw, dict):
        text = raw.get("text")
        if isinstance(text, str):
            cleaned = text.strip()
            return cleaned or None
        return json.dumps(raw)
    if isinstance(raw, str):
        cleaned = raw.strip()
        return cleaned or None
    return json.dumps(raw)


def _extract_declarations(meta: dict[str, Any]) -> tuple[str, ...]:
    raw_decls = meta.get("declarations")
    if not isinstance(raw_decls, list):
        return ()
    seen: list[str] = []
    for item in raw_decls:
        if isinstance(item, str):
            val = item.strip()
        elif isinstance(item, dict):
            val = str(item.get("name") or item.get("url") or "").strip()
        else:
            continue
        if val and val not in seen:
            seen.append(val)
    return tuple(seen)


def clean_markdown_description(description: str | None) -> str | None:
    """Collapses whitespace and strips NixOS markdown role markup from option descriptions."""
    if not description:
        return None
    cleaned = " ".join(
        line.strip() for line in description.splitlines() if line.strip()
    )
    if not cleaned:
        return None
    return re.sub(r"\{[a-z]+\}`([^`]+)`", r"\1", cleaned)


def iter_prefix_options(
    prefix: str, options: dict[str, dict[str, Any]]
) -> list[tuple[str, list[str], dict[str, Any]]]:
    """Returns sorted (key, rel_parts, meta) entries under prefix, skipping _module internals."""
    dot_prefix = f"{prefix}."
    entries: list[tuple[str, list[str], dict[str, Any]]] = []
    for key, meta in sorted(options.items()):
        if key != prefix and not key.startswith(dot_prefix):
            continue
        rel_parts = (
            key[len(dot_prefix) :].split(".") if key.startswith(dot_prefix) else []
        )
        if any(p == "_module" for p in rel_parts):
            continue
        entries.append((key, rel_parts, meta))
    return entries


def inspect_prefix(
    prefix: str,
    options: dict[str, dict[str, Any]],
) -> PrefixInspection:
    """Builds a structured metadata inspection report for NixOS options under a prefix."""
    summaries: list[OptionSummary] = []
    all_decls: list[str] = []

    for key, _, meta in iter_prefix_options(prefix, options):
        decls = _extract_declarations(meta)
        for d in decls:
            if d not in all_decls:
                all_decls.append(d)

        default_text = _extract_nix_value_text(
            meta.get("default") if "default" in meta else meta.get("defaultText")
        )
        example_text = _extract_nix_value_text(meta.get("example"))

        summaries.append(
            OptionSummary(
                path=key,
                type=str(meta.get("type", "")),
                default=default_text,
                example=example_text,
                description=clean_markdown_description(meta.get("description")),
                read_only=bool(meta.get("readOnly", False)),
                declarations=decls,
            )
        )

    if not summaries:
        raise ValueError(f"No NixOS options found under prefix '{prefix}'.")

    return PrefixInspection(
        prefix=prefix,
        declarations=tuple(all_decls),
        options=tuple(summaries),
    )


def _format_multiline_field(label: str, value: str) -> list[str]:
    if "\n" not in value:
        return [f"  {label}: {value}"]
    lines = [f"  {label}:"]
    for line in value.splitlines():
        lines.append(f"    {line}" if line else "")
    return lines


def format_inspection_text(report: PrefixInspection) -> str:
    """Formats a PrefixInspection as concise human- and agent-readable plain text."""
    lines: list[str] = [
        f"Prefix: {report.prefix} ({len(report.options)} options)",
    ]
    if report.declarations:
        lines.append("Declarations:")
        for decl in report.declarations:
            lines.append(f"  - {decl}")

    for opt in report.options:
        lines.append("")
        suffix = " [readOnly]" if opt.read_only else ""
        lines.append(f"{opt.path}{suffix}")
        if opt.type:
            lines.append(f"  type: {opt.type}")
        if opt.default is not None:
            lines.extend(_format_multiline_field("default", opt.default))
        if opt.example is not None:
            lines.extend(_format_multiline_field("example", opt.example))
        if opt.description:
            lines.append(f"  description: {opt.description}")

    return "\n".join(lines) + "\n"


def format_inspection_json(report: PrefixInspection) -> str:
    """Formats a PrefixInspection as indented JSON."""
    return json.dumps(report.to_dict(), indent=2) + "\n"
