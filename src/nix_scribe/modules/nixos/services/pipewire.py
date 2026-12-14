from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class PipewireExtraConfig(NixModule):
    client: dict[str, Any] = option()
    jack: dict[str, Any] = option()
    pipewire: dict[str, Any] = option()
    pipewire_pulse: dict[str, Any] = option("pipewire-pulse")


class PipewireWireplumber(NixModule):
    enable: bool = option()
    extraConfig: dict[str, Any] = option()


class Pipewire(
    NixModule,
    prefix="services.pipewire",
    claims={"pipewire"},
):
    """PipeWire multimedia and audio server configuration."""

    enable: bool = option()
    systemWide: bool = option()
    socketActivation: bool = option()
    alsa_enable: bool = option("alsa.enable")
    alsa_support32Bit: bool = option("alsa.support32Bit")
    pulse_enable: bool = option("pulse.enable")
    jack_enable: bool = option("jack.enable")
    extraConfig: PipewireExtraConfig = option()
    wireplumber: PipewireWireplumber = option()
