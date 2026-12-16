from nix_scribe.lib.nix_module import NixModule, option


class I18n(NixModule, prefix="i18n"):
    """System internationalization and locale configuration."""

    defaultLocale: str = option(nix_default="en_US.UTF-8")
    defaultCharset: str = option(nix_default="UTF-8")
    extraLocaleSettings: dict[str, str] = option()
    localeCharsets: dict[str, str] = option()
    extraLocales: list[str] = option()
