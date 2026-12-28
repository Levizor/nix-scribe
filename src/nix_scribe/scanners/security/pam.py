from typing import Any

from nix_scribe.lib.config_reader import ConfigReader
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.pam import parse_pam
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.security.pam import Pam, PamService

pam = Scanner("security.pam")

PAM_DIR = "/etc/pam.d"
PAM_CONF = "/etc/pam.conf"

GLOBAL_PAM_MODULES: tuple[tuple[str, str], ...] = (
    ("pam_ssh_agent_auth", "ssh_agent_auth_enable"),
    ("pam_u2f", "u2f_enable"),
    ("pam_yubico", "yubico_enable"),
    ("pam_mount", "mount_enable"),
    ("pam_howdy", "howdy_enable"),
)

SERVICE_PAM_MODULES: tuple[tuple[str, str], ...] = (
    ("pam_kwallet", "kwallet_enable"),
    ("pam_u2f", "u2f_enable"),
    ("pam_gnupg", "gnupg_enable"),
    ("pam_howdy", "howdy_enable"),
    ("pam_google_authenticator", "google_authenticator_enable"),
    ("pam_duo", "duo_security_enable"),
)


def _apply_modules(
    target: Any,
    rules: list[dict[str, Any]],
    mapping: tuple[tuple[str, str], ...],
) -> None:
    modules = [rule.get("module", "") for rule in rules]
    for needle, attr in mapping:
        if any(needle in module for module in modules):
            setattr(target, attr, True)


@pam.scanner()
def scan(context: SystemContext) -> Pam | None:
    has_pam_dir = context.path_exists(PAM_DIR)
    has_pam_conf = context.path_exists(PAM_CONF)

    if not has_pam_dir and not has_pam_conf:
        return None

    mod = Pam()
    reader = ConfigReader(context, parse_pam)

    if has_pam_dir:
        for filename in context.list_directory(PAM_DIR):
            service_path = f"{PAM_DIR}/{filename}"
            if not context.path_exists(service_path):
                continue
            rules = reader.read_config(service_path).get("rules", [])
            _apply_modules(mod, rules, GLOBAL_PAM_MODULES)
            svc = PamService()
            _apply_modules(svc, rules, SERVICE_PAM_MODULES)
            if svc.configured_fields():
                mod.services[filename] = svc

    if has_pam_conf:
        rules = reader.read_config(PAM_CONF).get("rules", [])
        _apply_modules(mod, rules, GLOBAL_PAM_MODULES)

    return mod
