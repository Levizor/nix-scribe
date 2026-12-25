"""Scan system locale defaults, per-category `LC_*` overrides, and generated locales.

Reads Debian/Ubuntu `/etc/default/locale` and `/var/lib/locales/supported.d` alongside
Arch/Fedora `/etc/locale.conf` and `/etc/locale.gen`. Normalizes UTF-8 spellings and
omits locales that NixOS compiles automatically.
"""

import logging

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kv import parse_kv
from nix_scribe.lib.parsers.locale import parse_locale_gen
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.i18n.i18n import I18n

logger = logging.getLogger(__name__)

i18n = Scanner("i18n", phase=ScannerPhase.NORMAL)

LOCALE_CONF_PATHS = ["/etc/default/locale", "/etc/locale.conf"]
LOCALE_GEN_PATHS = ["/etc/locale.gen", "/var/lib/locales/supported.d"]

EXTRA_LOCALE_KEYS = frozenset(
    {
        "LANGUAGE",
        "LC_CTYPE",
        "LC_NUMERIC",
        "LC_TIME",
        "LC_COLLATE",
        "LC_MONETARY",
        "LC_MESSAGES",
        "LC_PAPER",
        "LC_NAME",
        "LC_ADDRESS",
        "LC_TELEPHONE",
        "LC_MEASUREMENT",
        "LC_IDENTIFICATION",
    }
)

DEFAULT_NIXOS_LOCALES = frozenset({"C.UTF-8/UTF-8", "en_US.UTF-8/UTF-8"})
DEFAULT_LOCALE = "en_US.UTF-8"
DEFAULT_CHARSET = "UTF-8"


def _normalize_utf8(value: str) -> str:
    for variant in ("utf8", "utf-8", "UTF8"):
        value = value.replace(variant, "UTF-8")
    return value


def _read_locale_gen_entries(context: SystemContext) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    for path in LOCALE_GEN_PATHS:
        if not context.path_exists(path):
            continue
        try:
            if context.is_dir(path):
                for content in context.read_directory_files(path):
                    entries.extend(parse_locale_gen(content))
            else:
                content = context.read_file(path)
                if content is not None:
                    entries.extend(parse_locale_gen(content))
        except (OSError, UnicodeDecodeError) as e:
            logger.warning("Failed to read %s: %s", path, e)
    return entries


@i18n.scanner()
def scan(context: SystemContext) -> I18n | None:
    reader = ConfigReader(context, parse_kv)
    locale_conf = reader.read_merge_configs_from_paths_list(LOCALE_CONF_PATHS)

    default_locale: str | None = None
    raw_lang = locale_conf.get("LANG")
    if raw_lang is not None:
        lang = str(raw_lang).strip()
        if lang:
            default_locale = _normalize_utf8(lang)

    extra_locale_settings: dict[str, str] = {}
    for key, raw_val in locale_conf.items():
        if key not in EXTRA_LOCALE_KEYS or raw_val is None:
            continue
        val = str(raw_val).strip()
        if not val:
            continue
        # LANGUAGE is a colon-separated fallback list (e.g. "en_US:en"), not a single locale/charset.
        extra_locale_settings[key] = val if key == "LANGUAGE" else _normalize_utf8(val)

    locale_gen_entries = _read_locale_gen_entries(context)
    charset_by_locale: dict[str, str] = {}
    for loc, charset in locale_gen_entries:
        norm_loc = _normalize_utf8(loc)
        norm_charset = _normalize_utf8(charset)
        charset_by_locale.setdefault(norm_loc, norm_charset)

    default_charset: str | None = None
    if default_locale is not None and default_locale not in ("C", "POSIX"):
        detected_charset = charset_by_locale.get(default_locale)
        if detected_charset and detected_charset != DEFAULT_CHARSET:
            default_charset = detected_charset

    locale_charsets: dict[str, str] = {}
    for key, val in extra_locale_settings.items():
        if key == "LANGUAGE" or val in ("C", "POSIX"):
            continue
        detected_charset = charset_by_locale.get(val)
        if detected_charset and detected_charset != DEFAULT_CHARSET:
            locale_charsets[key] = detected_charset

    # NixOS builds C.UTF-8, en_US.UTF-8, defaultLocale, and extraLocaleSettings automatically.
    covered_locales = set(DEFAULT_NIXOS_LOCALES)
    eff_default_locale = default_locale or DEFAULT_LOCALE
    eff_default_charset = default_charset or DEFAULT_CHARSET
    covered_locales.add(f"{eff_default_locale}/{eff_default_charset}")
    for key, val in extra_locale_settings.items():
        if key == "LANGUAGE":
            continue
        covered_locales.add(f"{val}/{locale_charsets.get(key, DEFAULT_CHARSET)}")

    extra_locales: list[str] = []
    seen: set[str] = set()
    for loc, charset in locale_gen_entries:
        entry = f"{_normalize_utf8(loc)}/{_normalize_utf8(charset)}"
        if entry in covered_locales or entry in seen:
            continue
        seen.add(entry)
        extra_locales.append(entry)

    if not default_locale and not extra_locale_settings and not extra_locales:
        return None

    mod = I18n()
    if default_locale is not None:
        mod.defaultLocale = default_locale
    if default_charset is not None:
        mod.defaultCharset = default_charset
    if extra_locale_settings:
        mod.extraLocaleSettings = extra_locale_settings
    if locale_charsets:
        mod.localeCharsets = locale_charsets
    if extra_locales:
        mod.extraLocales = extra_locales

    return mod
