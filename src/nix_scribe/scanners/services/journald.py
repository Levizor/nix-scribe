import configparser
import logging

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.journald import Journald

logger = logging.getLogger(__name__)

journald = Scanner("services.journald", phase=ScannerPhase.NORMAL)

JOURNALD_PATHS = ["/etc/systemd/journald.conf", "/etc/systemd/journald.conf.d"]


@journald.scanner()
def scan(context: SystemContext) -> Journald | None:
    reader = ConfigReader(context, parse_ini, suffix=".conf", normalize=True)
    try:
        config = reader.read_merge_configs_from_paths_list(JOURNALD_PATHS)
    except configparser.Error as e:
        logger.warning("Failed to parse journald configuration: %s", e)
        return None

    raw_journal = config.get("Journal")
    if not isinstance(raw_journal, dict) or not raw_journal:
        return None

    return Journald(settings_Journal=raw_journal)
