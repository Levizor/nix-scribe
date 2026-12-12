import configparser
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


def _read_ini_config(
    reader: ConfigReader, context: SystemContext, path: str
) -> dict[str, dict[str, Any]]:
    if not context.path_exists(path):
        return {}

    try:
        raw = reader.read_config(path)
    except configparser.Error as e:
        logger.warning("Failed to parse %s: %s", path, e)
        return {}

    return {
        section: dict(options)
        for section, options in raw.items()
        if isinstance(options, dict) and options
    }


@bluetooth.scanner()
def scan(context: SystemContext) -> Bluetooth | None:
    if not context.systemctl.is_enabled(BLUETOOTH_UNIT):
        return None

    reader = ConfigReader(context, parse_ini)
    mod = Bluetooth(enable=True)

    main_settings = _read_ini_config(reader, context, MAIN_CONFIG_PATH)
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

    input_settings = _read_ini_config(reader, context, INPUT_CONFIG_PATH)
    if input_settings:
        mod.input = input_settings

    network_settings = _read_ini_config(reader, context, NETWORK_CONFIG_PATH)
    if network_settings:
        mod.network = network_settings

    return mod
