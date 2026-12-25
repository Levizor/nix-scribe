"""Scan earlyoom service enablement and `/etc/default/earlyoom` flags.

Ubuntu, Fedora, and Arch all ship `earlyoom.service` and source `EARLYOOM_ARGS`
from `/etc/default/earlyoom`. NixOS replaces `EnvironmentFile` with drop-in args,
so structured flags are mapped to module options and unrecognized flags pass
through via `extraArgs`.
"""

import logging
import shlex

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kv import parse_kv
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.scalars import parse_int
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.earlyoom import Earlyoom

logger = logging.getLogger(__name__)

earlyoom = Scanner("services.earlyoom", phase=ScannerPhase.NORMAL)

UNIT_NAME = "earlyoom.service"
CONFIG_PATH = "/etc/default/earlyoom"


def _parse_threshold_pair(raw: str) -> tuple[int, int | None] | None:
    parts = raw.split(",")
    if len(parts) not in (1, 2):
        return None
    term = parse_int(parts[0], minimum=1, maximum=100)
    if term is None:
        return None
    if len(parts) == 1:
        return term, None
    kill = parse_int(parts[1], minimum=1, maximum=100)
    if kill is None:
        return None
    return term, kill


def _apply_earlyoom_args(mod: Earlyoom, raw_args: str) -> None:
    try:
        tokens = shlex.split(raw_args)
    except ValueError as err:
        logger.warning("Could not parse EARLYOOM_ARGS in %s: %s", CONFIG_PATH, err)
        return

    extra_args: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--":
            extra_args.extend(tokens[i:])
            break

        if tok in ("-m", "-s", "-r"):
            if i + 1 >= len(tokens):
                extra_args.append(tok)
                i += 1
                continue
            val = tokens[i + 1]
            if tok == "-r":
                interval = parse_int(val)
                if interval is not None:
                    mod.reportInterval = interval
                else:
                    extra_args.extend([tok, val])
            else:
                pair = _parse_threshold_pair(val)
                if pair is not None:
                    term, kill = pair
                    if tok == "-m":
                        mod.freeMemThreshold = term
                        if kill is not None:
                            mod.freeMemKillThreshold = kill
                    else:
                        mod.freeSwapThreshold = term
                        if kill is not None:
                            mod.freeSwapKillThreshold = kill
                else:
                    extra_args.extend([tok, val])
            i += 2
            continue

        if tok.startswith(("-m", "-s", "-r")) and len(tok) > 2:
            flag, val = tok[:2], tok[2:]
            if flag == "-r":
                interval = parse_int(val)
                if interval is not None:
                    mod.reportInterval = interval
                else:
                    extra_args.append(tok)
            else:
                pair = _parse_threshold_pair(val)
                if pair is not None:
                    term, kill = pair
                    if flag == "-m":
                        mod.freeMemThreshold = term
                        if kill is not None:
                            mod.freeMemKillThreshold = kill
                    else:
                        mod.freeSwapThreshold = term
                        if kill is not None:
                            mod.freeSwapKillThreshold = kill
                else:
                    extra_args.append(tok)
            i += 1
            continue

        if tok == "-d":
            mod.enableDebugInfo = True
        elif tok == "-n":
            mod.enableNotifications = True
        elif (
            len(tok) > 2
            and tok.startswith("-")
            and not tok.startswith("--")
            and set(tok[1:]).issubset({"d", "n"})
        ):
            if "d" in tok[1:]:
                mod.enableDebugInfo = True
            if "n" in tok[1:]:
                mod.enableNotifications = True
        else:
            extra_args.append(tok)
        i += 1

    if extra_args:
        mod.extraArgs = extra_args


@earlyoom.scanner()
def scan(context: SystemContext) -> Earlyoom | None:
    if not context.systemctl.is_enabled(UNIT_NAME):
        return None

    mod = Earlyoom(enable=True)
    if not context.is_file(CONFIG_PATH):
        return mod

    reader = ConfigReader(context, parse_kv, normalize=False)
    config = reader.read_config(CONFIG_PATH)
    raw_args = config.get("EARLYOOM_ARGS")
    if isinstance(raw_args, str) and raw_args.strip():
        _apply_earlyoom_args(mod, raw_args)

    return mod
