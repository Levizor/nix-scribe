import json
import logging
import posixpath

from nix_scribe.export import nix_annotated, nix_raw
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.hardware.graphics import Graphics

logger = logging.getLogger(__name__)

graphics = Scanner("hardware.graphics", phase=ScannerPhase.NORMAL)

VULKAN_ICD_DIRS = [
    "/usr/share/vulkan/icd.d",
    "/etc/vulkan/icd.d",
]

EGL_VENDOR_DIRS = [
    "/usr/share/glvnd/egl_vendor.d",
    "/etc/glvnd/egl_vendor.d",
]

OPENCL_VENDOR_DIRS = [
    "/etc/OpenCL/vendors",
]

LIB_DIR_64_SPLIT = "/usr/lib64"
LIB_DIR_GENERIC = "/usr/lib"

DRI_DIRS_64 = [
    "/usr/lib/x86_64-linux-gnu/dri",
    "/usr/lib/aarch64-linux-gnu/dri",
    "/usr/lib64/dri",
    "/usr/lib/dri",
]

DRI_DIRS_64_SPLIT = [
    "/usr/lib/x86_64-linux-gnu/dri",
    "/usr/lib/aarch64-linux-gnu/dri",
    "/usr/lib64/dri",
]

DRI_DIRS_32_EXPLICIT = [
    "/usr/lib32/dri",
    "/usr/lib/i386-linux-gnu/dri",
]

SPLIT_LIB64_DRI_DIR = "/usr/lib64/dri"
SPLIT_LIB32_DRI_DIR = "/usr/lib/dri"

VDPAU_DIRS_64 = [
    "/usr/lib/x86_64-linux-gnu/vdpau",
    "/usr/lib/aarch64-linux-gnu/vdpau",
    "/usr/lib64/vdpau",
    "/usr/lib/vdpau",
]

VDPAU_DIRS_64_SPLIT = [
    "/usr/lib/x86_64-linux-gnu/vdpau",
    "/usr/lib/aarch64-linux-gnu/vdpau",
    "/usr/lib64/vdpau",
]

VDPAU_DIRS_32_EXPLICIT = [
    "/usr/lib32/vdpau",
    "/usr/lib/i386-linux-gnu/vdpau",
]

SPLIT_LIB64_VDPAU_DIR = "/usr/lib64/vdpau"
SPLIT_LIB32_VDPAU_DIR = "/usr/lib/vdpau"

LIB_DIRS_64 = [
    "/usr/lib/x86_64-linux-gnu",
    "/usr/lib/aarch64-linux-gnu",
    "/usr/lib64",
    "/usr/lib",
]

LIB_DIRS_64_SPLIT = [
    "/usr/lib/x86_64-linux-gnu",
    "/usr/lib/aarch64-linux-gnu",
    "/usr/lib64",
]

NVIDIA_BINARIES = ["nvidia-smi"]

NVIDIA_LIB32_PATHS_EXPLICIT = [
    "/usr/lib32/libGLX_nvidia.so.0",
    "/usr/lib/i386-linux-gnu/libGLX_nvidia.so.0",
]

NVIDIA_LIB64_SPLIT_PATH = "/usr/lib64/libGLX_nvidia.so.0"
NVIDIA_LIB32_SPLIT_PATH = "/usr/lib/libGLX_nvidia.so.0"

DRI_EXTRA_DRIVERS: dict[str, tuple[str, str]] = {
    "iHD_drv_video.so": ("intel-media-driver", "intel-media-driver"),
    "i965_drv_video.so": ("intel-vaapi-driver", "intel-vaapi-driver"),
}

VULKAN_32BIT_SUFFIXES = (
    ".i686.json",
    "_i686.json",
    ".i386.json",
    "_i386.json",
)

LIB32_PATH_MARKERS = (
    "/lib32/",
    "/i386-linux-gnu/",
)

NVIDIA_HINT = (
    'NVIDIA GPU driver artifacts detected; configure services.xserver.videoDrivers = [ "nvidia" ];'
    " and hardware.nvidia (including hardware.nvidia.open) manually"
)


def _is_shared_lib(filename: str) -> bool:
    return filename.endswith(".so") or ".so." in filename


def _matches_so_prefix(filename: str, base: str) -> bool:
    return filename == base or filename.startswith(f"{base}.")


def _list_files(context: SystemContext, directory: str) -> list[str]:
    if not context.is_dir(directory):
        return []
    return [
        entry
        for entry in context.list_directory(directory)
        if context.is_file(posixpath.join(directory, entry))
    ]


def _dir_has_shared_libs(context: SystemContext, directory: str) -> bool:
    return any(_is_shared_lib(name) for name in _list_files(context, directory))


def _same_inode(context: SystemContext, path_a: str, path_b: str) -> bool:
    st_a = context.stat(path_a)
    st_b = context.stat(path_b)
    if st_a is None or st_b is None:
        return False
    return (st_a.st_dev, st_a.st_ino) == (st_b.st_dev, st_b.st_ino)


def _has_separate_lib64(context: SystemContext) -> bool:
    """Returns True when /usr/lib64 and /usr/lib are distinct real directories (Fedora/RHEL/openSUSE)."""
    if not context.is_dir(LIB_DIR_64_SPLIT) or context.is_symlink(LIB_DIR_64_SPLIT):
        return False
    if not context.is_dir(LIB_DIR_GENERIC):
        return False
    return not _same_inode(context, LIB_DIR_64_SPLIT, LIB_DIR_GENERIC)


def _is_split_lib64_graphics(context: SystemContext) -> bool:
    """Returns True on multilib layouts where 64-bit graphics drivers live under /usr/lib64."""
    if not _has_separate_lib64(context):
        return False
    return (
        _dir_has_shared_libs(context, SPLIT_LIB64_DRI_DIR)
        or _dir_has_shared_libs(context, SPLIT_LIB64_VDPAU_DIR)
        or context.is_file(NVIDIA_LIB64_SPLIT_PATH)
    )


def _read_icd_library_path(context: SystemContext, path: str) -> str | None:
    try:
        raw = context.read_file(path)
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        logger.debug("Skipping unreadable ICD JSON %s: %s", path, e)
        return None
    if not isinstance(data, dict):
        return None
    icd = data.get("ICD")
    if not isinstance(icd, dict):
        return None
    lib_path = icd.get("library_path")
    return lib_path if isinstance(lib_path, str) else None


def _scan_vulkan_icds(context: SystemContext) -> tuple[bool, bool, bool]:
    """Returns `(has_vulkan, has_32bit, has_nvidia)` from Vulkan ICD manifests."""
    has_vulkan = False
    has_32bit = False
    has_nvidia = False

    for icd_dir in VULKAN_ICD_DIRS:
        for entry in _list_files(context, icd_dir):
            if not entry.endswith(".json"):
                continue
            has_vulkan = True
            lower = entry.lower()
            if lower.endswith(VULKAN_32BIT_SUFFIXES):
                has_32bit = True
            if "nvidia" in lower:
                has_nvidia = True

            lib_path = _read_icd_library_path(context, posixpath.join(icd_dir, entry))
            if lib_path:
                if any(marker in lib_path for marker in LIB32_PATH_MARKERS):
                    has_32bit = True
                if "nvidia" in lib_path.lower():
                    has_nvidia = True

    return has_vulkan, has_32bit, has_nvidia


def _scan_egl_vendors(context: SystemContext) -> tuple[bool, bool]:
    """Returns `(has_egl, has_nvidia)` from GLVND EGL vendor manifests."""
    has_egl = False
    has_nvidia = False

    for egl_dir in EGL_VENDOR_DIRS:
        for entry in _list_files(context, egl_dir):
            if not entry.endswith(".json"):
                continue
            has_egl = True
            if "nvidia" in entry.lower():
                has_nvidia = True
                continue
            lib_path = _read_icd_library_path(context, posixpath.join(egl_dir, entry))
            if lib_path and "nvidia" in lib_path.lower():
                has_nvidia = True

    return has_egl, has_nvidia


def _scan_opencl_vendors(
    context: SystemContext,
) -> tuple[set[str], set[str], bool]:
    """Returns `(extra_pkgs, claims, has_nvidia)` from /etc/OpenCL/vendors/*.icd."""
    extra_pkgs: set[str] = set()
    claims: set[str] = set()
    has_nvidia = False

    for ocl_dir in OPENCL_VENDOR_DIRS:
        for entry in _list_files(context, ocl_dir):
            if not entry.endswith(".icd"):
                continue
            lower = entry.lower()
            path = posixpath.join(ocl_dir, entry)
            try:
                content = context.read_file(path).strip().lower()
            except (OSError, UnicodeDecodeError) as e:
                logger.debug("Skipping unreadable OpenCL ICD %s: %s", path, e)
                content = ""

            if lower in ("intel.icd", "intel64.icd") or "libigdrcl" in content:
                extra_pkgs.add("intel-compute-runtime")
                claims.add("intel-compute-runtime")
            elif lower == "amdocl64.icd" or "libamdocl64" in content:
                extra_pkgs.add("rocmPackages.clr.icd")
                claims.add("rocmPackages.clr")
            elif (
                lower in ("rusticl.icd", "mesa.icd")
                or "librusticlopencl" in content
                or "libmesaopencl" in content
            ):
                extra_pkgs.add("mesa.opencl")
            elif lower == "nvidia.icd" or "libnvidia-opencl" in content:
                has_nvidia = True

    return extra_pkgs, claims, has_nvidia


def _scan_dri_dirs(
    context: SystemContext,
    directories: list[str],
) -> tuple[bool, set[str], set[str]]:
    """Returns `(has_dri_libs, extra_pkgs, claims)` across DRI driver directories."""
    has_dri = False
    extra_pkgs: set[str] = set()
    claims: set[str] = set()

    for dri_dir in directories:
        files = _list_files(context, dri_dir)
        for name in files:
            if _is_shared_lib(name):
                has_dri = True
            if name in DRI_EXTRA_DRIVERS:
                pkg_attr, claim_attr = DRI_EXTRA_DRIVERS[name]
                extra_pkgs.add(pkg_attr)
                claims.add(claim_attr)

    return has_dri, extra_pkgs, claims


def _scan_vdpau_dirs(
    context: SystemContext,
    directories: list[str],
) -> tuple[set[str], set[str]]:
    """Returns `(extra_pkgs, claims)` for VDPAU translation libraries."""
    extra_pkgs: set[str] = set()
    claims: set[str] = set()

    for vdpau_dir in directories:
        for name in _list_files(context, vdpau_dir):
            if _matches_so_prefix(name, "libvdpau_va_gl.so"):
                extra_pkgs.add("libvdpau-va-gl")
                claims.add("libvdpau-va-gl")

    return extra_pkgs, claims


def _has_vpl_gpu_rt(context: SystemContext, lib_dirs: list[str]) -> bool:
    for lib_dir in lib_dirs:
        for name in _list_files(context, lib_dir):
            if _matches_so_prefix(name, "libmfx-gen.so"):
                return True
    return False


def _has_nvidia_lib32(context: SystemContext, split_lib64: bool) -> bool:
    if any(context.is_file(p) for p in NVIDIA_LIB32_PATHS_EXPLICIT):
        return True
    if split_lib64 and context.is_file(NVIDIA_LIB32_SPLIT_PATH):
        if not context.is_file(NVIDIA_LIB64_SPLIT_PATH) or not _same_inode(
            context, NVIDIA_LIB64_SPLIT_PATH, NVIDIA_LIB32_SPLIT_PATH
        ):
            return True
    return False


@graphics.scanner()
def scan(context: SystemContext) -> Graphics | None:
    split_lib64 = _is_split_lib64_graphics(context)

    dri_dirs_64 = DRI_DIRS_64_SPLIT if split_lib64 else DRI_DIRS_64
    dri_dirs_32 = list(DRI_DIRS_32_EXPLICIT)
    if split_lib64 and not _same_inode(
        context, SPLIT_LIB64_DRI_DIR, SPLIT_LIB32_DRI_DIR
    ):
        dri_dirs_32.append(SPLIT_LIB32_DRI_DIR)

    vdpau_dirs_64 = VDPAU_DIRS_64_SPLIT if split_lib64 else VDPAU_DIRS_64
    vdpau_dirs_32 = list(VDPAU_DIRS_32_EXPLICIT)
    if split_lib64 and not _same_inode(
        context, SPLIT_LIB64_VDPAU_DIR, SPLIT_LIB32_VDPAU_DIR
    ):
        vdpau_dirs_32.append(SPLIT_LIB32_VDPAU_DIR)

    lib_dirs_64 = LIB_DIRS_64_SPLIT if split_lib64 else LIB_DIRS_64

    has_vulkan, has_vulkan_32, has_nvidia_vulkan = _scan_vulkan_icds(context)
    has_egl, has_nvidia_egl = _scan_egl_vendors(context)
    ocl_extra, ocl_claims, has_nvidia_ocl = _scan_opencl_vendors(context)

    has_dri_64, dri_extra_64, dri_claims_64 = _scan_dri_dirs(context, dri_dirs_64)
    has_dri_32, dri_extra_32, _ = _scan_dri_dirs(context, dri_dirs_32)

    vdpau_extra_64, vdpau_claims_64 = _scan_vdpau_dirs(context, vdpau_dirs_64)
    vdpau_extra_32, _ = _scan_vdpau_dirs(context, vdpau_dirs_32)

    extra_64 = dri_extra_64 | vdpau_extra_64 | ocl_extra
    claims = dri_claims_64 | vdpau_claims_64 | ocl_claims

    if _has_vpl_gpu_rt(context, lib_dirs_64):
        extra_64.add("vpl-gpu-rt")
        claims.add("vpl-gpu-rt")

    extra_32 = dri_extra_32 | vdpau_extra_32

    has_nvidia_32 = _has_nvidia_lib32(context, split_lib64)
    has_nvidia_bin = any(context.find_executable_path(b) for b in NVIDIA_BINARIES)
    has_nvidia = (
        has_nvidia_vulkan
        or has_nvidia_egl
        or has_nvidia_ocl
        or has_nvidia_bin
        or has_nvidia_32
    )

    has_32bit = has_dri_32 or has_vulkan_32 or bool(extra_32) or has_nvidia_32

    has_graphics = (
        has_vulkan or has_egl or has_dri_64 or has_32bit or has_nvidia or bool(extra_64)
    )
    if not has_graphics:
        return None

    mod = Graphics(enable=True)
    if has_nvidia:
        mod.enable = nix_annotated(True, comment=NVIDIA_HINT)

    if has_32bit:
        mod.enable32Bit = True

    if extra_64:
        mod.extraPackages = [nix_raw(f"pkgs.{attr}") for attr in sorted(extra_64)]

    if extra_32:
        mod.extraPackages32 = [
            nix_raw(f"pkgs.pkgsi686Linux.{attr}") for attr in sorted(extra_32)
        ]

    if claims:
        mod.claim(*sorted(claims))

    return mod
