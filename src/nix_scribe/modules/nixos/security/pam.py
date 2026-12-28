from nix_scribe.lib.nix_module import NixModule, option


class PamService(NixModule):
    kwallet_enable: bool = option("kwallet.enable", nix_default=False)
    u2f_enable: bool = option("u2f.enable")
    gnupg_enable: bool = option("gnupg.enable", nix_default=False)
    howdy_enable: bool = option("howdy.enable")
    google_authenticator_enable: bool = option(
        "googleAuthenticator.enable", nix_default=False
    )
    duo_security_enable: bool = option("duoSecurity.enable", nix_default=False)


class Pam(NixModule, prefix="security.pam"):
    """PAM (Pluggable Authentication Modules) Configuration"""

    ssh_agent_auth_enable: bool = option("sshAgentAuth.enable", nix_default=False)
    u2f_enable: bool = option("u2f.enable", nix_default=False)
    yubico_enable: bool = option("yubico.enable", nix_default=False)
    mount_enable: bool = option("mount.enable", nix_default=False)
    howdy_enable: bool = option("howdy.enable")
    services: dict[str, PamService] = option()
