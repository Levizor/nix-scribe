from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class LibvirtdQemu(NixModule):
    runAsRoot: bool = option(nix_default=True)
    swtpm_enable: bool = option("swtpm.enable", claims={"swtpm"}, nix_default=False)
    vhostUserPackages: list[Any] = option(arguments={"pkgs"})


class Libvirtd(
    NixModule,
    prefix="virtualisation.libvirtd",
    claims={"libvirt", "qemu"},
):
    """Libvirt virtualization daemon configuration."""

    enable: bool = option(nix_default=False)
    allowedBridges: list[str] = option(nix_default=["virbr0"])
    dbus_enable: bool = option(
        "dbus.enable", claims={"libvirt-dbus"}, nix_default=False
    )
    firewallBackend: str = option()
    nss_enable: bool = option("nss.enable", nix_default=False)
    nss_enableGuest: bool = option("nss.enableGuest", nix_default=False)
    onBoot: str = option(nix_default="start")
    onShutdown: str = option(nix_default="suspend")
    parallelShutdown: int = option(nix_default=0)
    qemu: LibvirtdQemu = option()
    shutdownTimeout: int = option(nix_default=300)
    startDelay: int = option(nix_default=0)
