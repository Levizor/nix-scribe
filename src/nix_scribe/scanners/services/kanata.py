"""Scan Kanata keyboard remapper service and `/etc/kanata/*.kbd` configs.

Checks `kanata.service` and `kanata@.service` template instances for systemd
enablement (AUR ships `kanata.service`; custom setups commonly use templated
instances) and emits non-empty `/etc/kanata/*.kbd` files as `Asset`s under
`services.kanata.keyboards.<name>.configFile`.
"""

import posixpath

from nix_scribe.lib.asset import Asset
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.kanata import Kanata, KanataKeyboardsEntry

kanata = Scanner("services.kanata", phase=ScannerPhase.NORMAL)

UNIT_NAME = "kanata.service"
TEMPLATE_UNIT = "kanata@.service"
CONFIG_DIR = "/etc/kanata"
CONFIG_SUFFIX = ".kbd"


def _is_enabled(context: SystemContext) -> bool:
    return context.systemctl.is_enabled(UNIT_NAME) or bool(
        context.systemctl.enabled_instances(TEMPLATE_UNIT)
    )


def _scan_keyboards(context: SystemContext) -> dict[str, KanataKeyboardsEntry]:
    keyboards: dict[str, KanataKeyboardsEntry] = {}
    for path in context.list_files(CONFIG_DIR, suffix=CONFIG_SUFFIX):
        name = posixpath.basename(path).removesuffix(CONFIG_SUFFIX)
        if not name:
            continue

        content = context.read_file(path)
        if content is None or not content.strip():
            continue

        keyboards[name] = KanataKeyboardsEntry(
            configFile=Asset(f"kanata-{name}.kbd", content)
        )

    return keyboards


@kanata.scanner()
def scan(context: SystemContext) -> Kanata | None:
    enabled = _is_enabled(context)
    keyboards = _scan_keyboards(context)

    if not enabled and not keyboards:
        return None

    mod = Kanata(enable=True)
    if keyboards:
        mod.keyboards = keyboards
    return mod
