import logging
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_bool, parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.hardware.bluetooth import Bluetooth

logger = logging.getLogger(__name__)

bluetooth = Scanner("hardware.bluetooth", phase=ScannerPhase.NORMAL)

BLUETOOTH_UNIT = "bluetooth.service"
MAIN_CONFIG_PATH = "/etc/bluetooth/main.conf"
INPUT_CONFIG_PATH = "/etc/bluetooth/input.conf"
NETWORK_CONFIG_PATH = "/etc/bluetooth/network.conf"


def _non_empty_sections(raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        section: dict(options)
        for section, options in raw.items()
        if isinstance(options, dict) and options
    }


@bluetooth.scanner()
def scan(context: SystemContext) -> Bluetooth | None:
    if not context.systemctl.is_enabled(BLUETOOTH_UNIT):
        return None

    reader = ConfigReader(context, parse_ini, normalize=True)
    mod = Bluetooth(enable=True)

    if context.path_exists(MAIN_CONFIG_PATH):
        main_settings = _non_empty_sections(reader.read_config(MAIN_CONFIG_PATH))
        policy = main_settings.get("Policy")
        if isinstance(policy, dict) and "AutoEnable" in policy:
            raw_auto_enable = policy.pop("AutoEnable")
            parsed = parse_bool(raw_auto_enable)
            if parsed is not None:
                mod.powerOnBoot = parsed
            else:
                logger.warning(
                    "Ignoring invalid boolean value for Policy.AutoEnable: %r",
                    raw_auto_enable,
                )
            if not policy:
                main_settings.pop("Policy")

        if main_settings:
            mod.settings = main_settings

    if context.path_exists(INPUT_CONFIG_PATH):
        input_settings = _non_empty_sections(reader.read_config(INPUT_CONFIG_PATH))
        if input_settings:
            mod.input = input_settings

    if context.path_exists(NETWORK_CONFIG_PATH):
        network_settings = _non_empty_sections(reader.read_config(NETWORK_CONFIG_PATH))
        if network_settings:
            mod.network = network_settings

    return mod
