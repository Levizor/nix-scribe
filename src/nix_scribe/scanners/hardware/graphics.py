"""Scan distro GPU artifacts for ``hardware.graphics`` configuration.

Inspects DRI and VDPAU driver libraries, Vulkan/EGL/OpenCL ICD manifests, and
32-bit multilib paths across Arch, Debian/Ubuntu, and Fedora layouts to infer
acceleration, 32-bit support, and extra media/compute packages. NVIDIA driver
artifacts attach a manual-setup hint rather than emitting ``hardware.nvidia``.
"""

import posixpath

from nix_scribe.export import nix_annotated, nix_raw, nix_with_expr
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.icd import parse_icd_json, parse_opencl_icd
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.hardware.graphics import Graphics

graphics = Scanner("hardware.graphics", phase=ScannerPhase.NORMAL)

VULKAN_ICD_DIRS = ("/usr/share/vulkan/icd.d", "/etc/vulkan/icd.d")
EGL_VENDOR_DIRS = ("/usr/share/glvnd/egl_vendor.d", "/etc/glvnd/egl_vendor.d")
OPENCL_VENDOR_DIR = "/etc/OpenCL/vendors"

LIB_DIR_GENERIC = "/usr/lib"
LIB_DIR_64_SPLIT = "/usr/lib64"
LIB_DIRS_64_BASE = (
    "/usr/lib/x86_64-linux-gnu",
    "/usr/lib/aarch64-linux-gnu",
    LIB_DIR_64_SPLIT,
)
LIB_DIRS_32_BASE = ("/usr/lib32", "/usr/lib/i386-linux-gnu")

NVIDIA_BINARY = "nvidia-smi"
NVIDIA_GLX_LIB = "libGLX_nvidia.so.0"
VULKAN_32BIT_SUFFIXES = (".i686.json", "_i686.json", ".i386.json", "_i386.json")
LIB32_PATH_MARKERS = ("/lib32/", "/i386-linux-gnu/")

# subdir -> ((soname_prefix, nixpkgs_attr, multilib),)
EXTRA_LIB_RULES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "dri": (
        ("iHD_drv_video.so", "intel-media-driver", True),
        ("i965_drv_video.so", "intel-vaapi-driver", True),
    ),
    "vdpau": (("libvdpau_va_gl.so", "libvdpau-va-gl", True),),
    # Intel oneVPL GPU runtime ships libmfx-gen.so directly in libdir (64-bit only).
    "": (("libmfx-gen.so", "vpl-gpu-rt", False),),
}

# nixpkgs_attr -> (filenames, library_markers, claim_attr)
OPENCL_VENDORS: dict[str, tuple[tuple[str, ...], tuple[str, ...], str | None]] = {
    "intel-compute-runtime": (
        ("intel.icd", "intel64.icd"),
        ("libigdrcl",),
        "intel-compute-runtime",
    ),
    # ROCm exposes the OpenCL ICD via .icd while the package claim is rocmPackages.clr.
    "rocmPackages.clr.icd": (("amdocl64.icd",), ("libamdocl64",), "rocmPackages.clr"),
    # Mesa OpenCL is already covered by the module-level mesa package claim.
    "mesa.opencl": (
        ("rusticl.icd", "mesa.icd"),
        ("librusticlopencl", "libmesaopencl"),
        None,
    ),
}

# Attach NVIDIA setup as an eval-safe comment rather than setting hardware.nvidia:
# it requires nixpkgs.config.allowUnfree and a GPU-generation-specific open choice.
NVIDIA_HINT = (
    'NVIDIA GPU driver artifacts detected; configure services.xserver.videoDrivers = [ "nvidia" ];'
    " and hardware.nvidia (including hardware.nvidia.open) manually"
)


def _is_shared_lib(filename: str) -> bool:
    return filename.endswith(".so") or ".so." in filename


def _resolve_lib_dirs(
    context: SystemContext,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    # Arch symlinks /usr/lib64 -> lib and Ubuntu only puts ld-linux there; require
    # GPU libs under /usr/lib64 (e.g. /usr/lib64/dri) to treat /usr/lib as 32-bit.
    split_lib64 = context.has_separate_lib64() and (
        any(
            _is_shared_lib(name)
            for sub in ("dri", "vdpau")
            for name in context.list_files(
                posixpath.join(LIB_DIR_64_SPLIT, sub), full_paths=False
            )
        )
        or context.is_file(posixpath.join(LIB_DIR_64_SPLIT, NVIDIA_GLX_LIB))
    )
    if split_lib64:
        return LIB_DIRS_64_BASE, (*LIB_DIRS_32_BASE, LIB_DIR_GENERIC)
    return (*LIB_DIRS_64_BASE, LIB_DIR_GENERIC), LIB_DIRS_32_BASE


def _scan_icd_json_dirs(
    context: SystemContext, directories: tuple[str, ...], *, check_32bit: bool = False
) -> tuple[bool, bool, bool]:
    reader = ConfigReader(context, parse_icd_json, normalize=False)
    found = has_32bit = has_nvidia = False
    for directory in directories:
        for path in context.list_files(directory, suffix=".json"):
            found = True
            name = posixpath.basename(path).lower()
            lib_path = reader.read_config(path).get("library_path", "")
            if "nvidia" in name or "nvidia" in lib_path.lower():
                has_nvidia = True
            if check_32bit and (
                name.endswith(VULKAN_32BIT_SUFFIXES)
                or any(marker in lib_path for marker in LIB32_PATH_MARKERS)
            ):
                has_32bit = True
    return found, has_32bit, has_nvidia


def _scan_opencl_vendors(context: SystemContext) -> tuple[set[str], set[str], bool]:
    reader = ConfigReader(context, parse_opencl_icd, normalize=False)
    extra: set[str] = set()
    claims: set[str] = set()
    has_nvidia = False
    # Only match known GPU OpenCL vendors so CPU-only ICDs (e.g. pocl.icd)
    # do not enable hardware.graphics on headless systems.
    for path in context.list_files(OPENCL_VENDOR_DIR, suffix=".icd"):
        name = posixpath.basename(path).lower()
        lib = reader.read_config(path).get("library", "").lower()
        if name == "nvidia.icd" or "libnvidia-opencl" in lib:
            has_nvidia = True
            continue
        for pkg_attr, (names, markers, claim_attr) in OPENCL_VENDORS.items():
            if name in names or any(m in lib for m in markers):
                extra.add(pkg_attr)
                if claim_attr:
                    claims.add(claim_attr)
                break
    return extra, claims, has_nvidia


def _scan_lib_dirs(
    context: SystemContext, lib_dirs: tuple[str, ...], *, is_32bit: bool
) -> tuple[bool, set[str]]:
    has_dri = False
    extra: set[str] = set()
    for base_dir in lib_dirs:
        for subdir, rules in EXTRA_LIB_RULES.items():
            active = [(p, a) for p, a, multi in rules if not is_32bit or multi]
            if not active:
                continue
            target = posixpath.join(base_dir, subdir) if subdir else base_dir
            for name in context.list_files(target, full_paths=False):
                if subdir == "dri" and _is_shared_lib(name):
                    has_dri = True
                for prefix, pkg_attr in active:
                    if name == prefix or name.startswith(f"{prefix}."):
                        extra.add(pkg_attr)
    return has_dri, extra


@graphics.scanner()
def scan(context: SystemContext) -> Graphics | None:
    lib_dirs_64, lib_dirs_32 = _resolve_lib_dirs(context)
    has_vulkan, has_vulkan_32, nvidia_vk = _scan_icd_json_dirs(
        context, VULKAN_ICD_DIRS, check_32bit=True
    )
    has_egl, _, nvidia_egl = _scan_icd_json_dirs(context, EGL_VENDOR_DIRS)
    ocl_extra, ocl_claims, nvidia_ocl = _scan_opencl_vendors(context)
    has_dri_64, lib_extra_64 = _scan_lib_dirs(context, lib_dirs_64, is_32bit=False)
    has_dri_32, extra_32 = _scan_lib_dirs(context, lib_dirs_32, is_32bit=True)

    extra_64 = lib_extra_64 | ocl_extra
    claims = lib_extra_64 | ocl_claims
    nvidia_32 = any(
        context.is_file(posixpath.join(d, NVIDIA_GLX_LIB)) for d in lib_dirs_32
    )
    nvidia_bin = bool(context.find_executable_path(NVIDIA_BINARY))
    has_nvidia = nvidia_vk or nvidia_egl or nvidia_ocl or nvidia_32 or nvidia_bin
    has_32bit = has_dri_32 or has_vulkan_32 or bool(extra_32) or nvidia_32

    if not (has_vulkan or has_egl or has_dri_64 or has_32bit or has_nvidia or extra_64):
        return None

    mod = Graphics(
        enable=nix_annotated(True, comment=NVIDIA_HINT) if has_nvidia else True
    )
    if has_32bit:
        mod.enable32Bit = True
    if extra_64:
        mod.extraPackages = nix_with_expr(
            "pkgs", [nix_raw(attr) for attr in sorted(extra_64)]
        )
    if extra_32:
        mod.extraPackages32 = nix_with_expr(
            "pkgs.pkgsi686Linux", [nix_raw(attr) for attr in sorted(extra_32)]
        )
    if claims:
        mod.claim(*sorted(claims))
    return mod
