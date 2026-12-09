from nix_scribe.lib.nix_module import NixModule, option


class I18n(NixModule, prefix="i18n"):
    """System internationalization and locale configuration."""

    defaultLocale: str = option()
    defaultCharset: str = option()
    extraLocaleSettings: dict[str, str] = option()
    localeCharsets: dict[str, str] = option()
    extraLocales: list[str] = option()
