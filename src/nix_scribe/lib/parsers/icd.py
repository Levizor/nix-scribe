from nix_scribe.lib.parsers.json import parse_json


def parse_icd_json(content: str) -> dict[str, str]:
    """Parse a Khronos JSON ICD manifest (Vulkan or GLVND EGL).

    Returns ``{"library_path": <path>}`` when ``ICD.library_path`` is a
    non-empty string, or ``{}`` otherwise.
    """
    data = parse_json(content)
    icd = data.get("ICD")
    if not isinstance(icd, dict):
        return {}
    library_path = icd.get("library_path")
    if isinstance(library_path, str) and library_path.strip():
        return {"library_path": library_path.strip()}
    return {}


def parse_opencl_icd(content: str) -> dict[str, str]:
    """Parse an OpenCL vendor ``.icd`` file into ``{"library": <soname-or-path>}``."""
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if line:
            return {"library": line}
    return {}
