import re

# Reverse-DNS Flatpak app ID with at least three dot-separated segments.
_FLATPAK_APP_ID_RE = re.compile(
    r"^[A-Za-z0-9_][A-Za-z0-9_-]*(\.[A-Za-z0-9_][A-Za-z0-9_-]*){2,}$"
)


def is_valid_flatpak_app_id(app_id: str) -> bool:
    """Returns True if app_id matches the reverse-DNS Flatpak application ID format."""
    if not app_id or app_id.startswith("."):
        return False
    return bool(_FLATPAK_APP_ID_RE.match(app_id))


def parse_flatpak_ref_remote(ref_parts: tuple[str, ...]) -> tuple[str, str] | None:
    """Extracts (remote, app_id) from an OSTree remote ref path tuple, ignoring runtimes."""
    if len(ref_parts) < 5:
        return None
    if ref_parts[0] != "refs" or ref_parts[1] != "remotes" or ref_parts[3] != "app":
        return None

    remote = ref_parts[2]
    app_id = ref_parts[4]
    if not remote or remote.startswith("."):
        return None
    if not is_valid_flatpak_app_id(app_id):
        return None
    return (remote, app_id)
