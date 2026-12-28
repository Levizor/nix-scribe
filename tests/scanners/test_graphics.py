import json
from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult

from nix_scribe.export import AnnotatedExpr, NixRenderer, nix_raw, nix_with_expr
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.hardware.graphics import NVIDIA_HINT, graphics


def _touch(root: Path, rel_path: str, content: str = "") -> Path:
    path = root / rel_path.lstrip("/")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _write_icd_json(root: Path, rel_path: str, library_path: str) -> Path:
    payload = {
        "file_format_version": "1.0.0",
        "ICD": {
            "library_path": library_path,
            "api_version": "1.3.274",
        },
    }
    return _touch(root, rel_path, json.dumps(payload))


def test_graphics_scanner_empty(tmp_path: Path) -> None:
    assert graphics.scan(SystemContext(tmp_path)) is None


def test_graphics_scanner_headless_empty_dirs_and_cpu_opencl_returns_none(
    tmp_path: Path,
) -> None:
    (tmp_path / "usr" / "lib" / "dri").mkdir(parents=True)
    (tmp_path / "usr" / "lib64" / "dri").mkdir(parents=True)
    (tmp_path / "usr" / "share" / "vulkan" / "icd.d" / "fake.json").mkdir(parents=True)
    (tmp_path / "usr" / "share" / "glvnd" / "egl_vendor.d").mkdir(parents=True)
    _touch(tmp_path, "/etc/OpenCL/vendors/pocl.icd", "libpocl.so.2\n")

    assert graphics.scan(SystemContext(tmp_path)) is None


def test_graphics_scanner_arch_64bit_only_no_32bit_false_positive(
    tmp_path: Path,
) -> None:
    (tmp_path / "usr" / "lib" / "dri").mkdir(parents=True)
    (tmp_path / "usr" / "lib64").symlink_to("lib")
    _touch(tmp_path, "/usr/lib/dri/libdril_dri.so")
    (tmp_path / "usr" / "lib" / "dri" / "radeonsi_dri.so").symlink_to("libdril_dri.so")
    _write_icd_json(
        tmp_path,
        "/usr/share/vulkan/icd.d/radeon_icd.x86_64.json",
        "/usr/lib/libvulkan_radeon.so",
    )
    _write_icd_json(
        tmp_path,
        "/usr/share/glvnd/egl_vendor.d/50_mesa.json",
        "libEGL_mesa.so.0",
    )

    mod = graphics.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.enable32Bit is None
    assert mod.extraPackages is None
    assert mod.extraPackages32 is None
    assert mod.resolve_claims() == {"mesa"}

    cfg = emit_config(mod, source="hardware.graphics", prefix=mod.prefix)
    assert cfg.get(("hardware", "graphics", "enable")).value is True
    assert cfg.get(("hardware", "graphics", "enable32Bit")) is None
    assert cfg.get(("hardware", "graphics", "extraPackages")) is None
    assert cfg.get(("hardware", "graphics", "extraPackages32")) is None
    assert cfg.all_arguments() == set()


def test_graphics_scanner_arch_multilib_and_intel_extras(tmp_path: Path) -> None:
    (tmp_path / "usr" / "lib" / "dri").mkdir(parents=True)
    (tmp_path / "usr" / "lib64").symlink_to("lib")
    _touch(tmp_path, "/usr/lib/dri/iris_dri.so")
    _touch(tmp_path, "/usr/lib/dri/iHD_drv_video.so")
    _touch(tmp_path, "/usr/lib/vdpau/libvdpau_va_gl.so.1")
    _touch(tmp_path, "/usr/lib/libmfx-gen.so.1.2")
    _touch(tmp_path, "/usr/lib32/dri/iris_dri.so")
    _touch(tmp_path, "/usr/lib32/dri/iHD_drv_video.so")
    _touch(tmp_path, "/usr/lib32/vdpau/libvdpau_va_gl.so")
    _write_icd_json(
        tmp_path,
        "/usr/share/vulkan/icd.d/intel_icd.i686.json",
        "/usr/lib32/libvulkan_intel.so",
    )
    _touch(
        tmp_path,
        "/etc/OpenCL/vendors/intel.icd",
        "/usr/lib/intel-opencl/libigdrcl.so\n",
    )

    mod = graphics.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.enable32Bit is True
    assert mod.extraPackages == nix_with_expr(
        "pkgs",
        [
            nix_raw("intel-compute-runtime"),
            nix_raw("intel-media-driver"),
            nix_raw("libvdpau-va-gl"),
            nix_raw("vpl-gpu-rt"),
        ],
    )
    assert mod.extraPackages32 == nix_with_expr(
        "pkgs.pkgsi686Linux",
        [
            nix_raw("intel-media-driver"),
            nix_raw("libvdpau-va-gl"),
        ],
    )
    assert mod.resolve_claims() == {
        "mesa",
        "intel-compute-runtime",
        "intel-media-driver",
        "libvdpau-va-gl",
        "vpl-gpu-rt",
    }

    cfg = emit_config(mod, source="hardware.graphics", prefix=mod.prefix)
    assert cfg.get(("hardware", "graphics", "enable")).value is True
    assert cfg.get(("hardware", "graphics", "enable32Bit")).value is True
    assert cfg.get(("hardware", "graphics", "extraPackages")).value == nix_with_expr(
        "pkgs",
        [
            nix_raw("intel-compute-runtime"),
            nix_raw("intel-media-driver"),
            nix_raw("libvdpau-va-gl"),
            nix_raw("vpl-gpu-rt"),
        ],
    )
    assert cfg.get(("hardware", "graphics", "extraPackages32")).value == nix_with_expr(
        "pkgs.pkgsi686Linux",
        [
            nix_raw("intel-media-driver"),
            nix_raw("libvdpau-va-gl"),
        ],
    )
    assert cfg.all_arguments() == {"pkgs"}


def test_graphics_scanner_ubuntu_64bit_only_with_lib64_loader(tmp_path: Path) -> None:
    _touch(tmp_path, "/usr/lib64/ld-linux-x86-64.so.2")
    _touch(tmp_path, "/usr/lib/x86_64-linux-gnu/dri/iris_dri.so")
    _touch(tmp_path, "/usr/lib/x86_64-linux-gnu/dri/i965_drv_video.so")
    _write_icd_json(
        tmp_path,
        "/usr/share/vulkan/icd.d/intel_icd.x86_64.json",
        "/usr/lib/x86_64-linux-gnu/libvulkan_intel.so",
    )

    mod = graphics.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.enable32Bit is None
    assert mod.extraPackages == nix_with_expr("pkgs", [nix_raw("intel-vaapi-driver")])
    assert mod.extraPackages32 is None
    assert mod.resolve_claims() == {"mesa", "intel-vaapi-driver"}


def test_graphics_scanner_ubuntu_i386_multiarch(tmp_path: Path) -> None:
    _touch(tmp_path, "/usr/lib/x86_64-linux-gnu/dri/iris_dri.so")
    _touch(tmp_path, "/usr/lib/i386-linux-gnu/dri/i965_drv_video.so")
    _write_icd_json(
        tmp_path,
        "/usr/share/vulkan/icd.d/custom_intel.json",
        "/usr/lib/i386-linux-gnu/libvulkan_intel.so",
    )

    mod = graphics.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.enable32Bit is True
    assert mod.extraPackages is None
    assert mod.extraPackages32 == nix_with_expr(
        "pkgs.pkgsi686Linux", [nix_raw("intel-vaapi-driver")]
    )


def test_graphics_scanner_fedora_64bit_only(tmp_path: Path) -> None:
    _touch(tmp_path, "/usr/lib64/dri/radeonsi_dri.so")
    (tmp_path / "usr" / "lib" / "dri").mkdir(parents=True)

    mod = graphics.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.enable32Bit is None
    assert mod.extraPackages is None
    assert mod.extraPackages32 is None


def test_graphics_scanner_fedora_multilib_separates_64_and_32_drivers(
    tmp_path: Path,
) -> None:
    _touch(tmp_path, "/usr/lib64/dri/radeonsi_dri.so")
    _touch(tmp_path, "/usr/lib/dri/radeonsi_dri.so")
    _touch(tmp_path, "/usr/lib/dri/iHD_drv_video.so")

    mod = graphics.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.enable32Bit is True
    assert mod.extraPackages is None
    assert mod.extraPackages32 == nix_with_expr(
        "pkgs.pkgsi686Linux", [nix_raw("intel-media-driver")]
    )


def test_graphics_scanner_opencl_rocm_and_rusticl(tmp_path: Path) -> None:
    _touch(tmp_path, "/etc/OpenCL/vendors/amdocl64.icd", "libamdocl64.so\n")
    _touch(tmp_path, "/etc/OpenCL/vendors/rusticl.icd", "libRusticlOpenCL.so.1\n")

    mod = graphics.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.extraPackages == nix_with_expr(
        "pkgs",
        [
            nix_raw("mesa.opencl"),
            nix_raw("rocmPackages.clr.icd"),
        ],
    )
    assert mod.resolve_claims() == {"mesa", "rocmPackages.clr"}


@pytest.mark.parametrize(
    ("rel_path", "content"),
    [
        (
            "/usr/share/vulkan/icd.d/nvidia_icd.json",
            json.dumps({"ICD": {"library_path": "libGLX_nvidia.so.0"}}),
        ),
        (
            "/usr/share/glvnd/egl_vendor.d/10_nvidia.json",
            json.dumps({"ICD": {"library_path": "libEGL_nvidia.so.0"}}),
        ),
        (
            "/etc/OpenCL/vendors/nvidia.icd",
            "libnvidia-opencl.so.1\n",
        ),
        (
            "/usr/bin/nvidia-smi",
            "",
        ),
    ],
)
def test_graphics_scanner_nvidia_attaches_hint(
    tmp_path: Path,
    rel_path: str,
    content: str,
) -> None:
    _touch(tmp_path, rel_path, content)

    mod = graphics.scan(SystemContext(tmp_path))

    assert mod is not None
    assert isinstance(mod.enable, AnnotatedExpr)
    assert mod.enable.value is True
    assert mod.enable.comment == NVIDIA_HINT

    cfg = emit_config(mod, source="hardware.graphics", prefix=mod.prefix)
    rendered = NixRenderer().render_configuration(cfg)
    assert f"# {NVIDIA_HINT}" in rendered
    assert "enable = true;" in rendered


def test_graphics_scanner_nvidia_32bit_lib_enables_32bit_and_hint(
    tmp_path: Path,
) -> None:
    _touch(tmp_path, "/usr/lib32/libGLX_nvidia.so.0")

    mod = graphics.scan(SystemContext(tmp_path))

    assert mod is not None
    assert isinstance(mod.enable, AnnotatedExpr)
    assert mod.enable.value is True
    assert mod.enable.comment == NVIDIA_HINT
    assert mod.enable32Bit is True


def test_graphics_scanner_malformed_icd_json_still_enables(tmp_path: Path) -> None:
    _touch(tmp_path, "/usr/share/vulkan/icd.d/broken.json", "{not valid json")

    mod = graphics.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.enable32Bit is None


@pytest.mark.nix_eval
def test_graphics_full_config_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    (tmp_path / "usr" / "lib" / "dri").mkdir(parents=True)
    (tmp_path / "usr" / "lib64").symlink_to("lib")
    _touch(tmp_path, "/usr/lib/dri/iris_dri.so")
    _touch(tmp_path, "/usr/lib/dri/iHD_drv_video.so")
    _touch(tmp_path, "/usr/lib/dri/i965_drv_video.so")
    _touch(tmp_path, "/usr/lib/vdpau/libvdpau_va_gl.so")
    _touch(tmp_path, "/usr/lib/libmfx-gen.so.1.2")
    _touch(tmp_path, "/usr/lib32/dri/iHD_drv_video.so")
    _touch(tmp_path, "/usr/lib32/dri/i965_drv_video.so")
    _touch(tmp_path, "/usr/lib32/vdpau/libvdpau_va_gl.so")
    _touch(tmp_path, "/etc/OpenCL/vendors/intel.icd", "libigdrcl.so\n")
    _touch(tmp_path, "/etc/OpenCL/vendors/amdocl64.icd", "libamdocl64.so\n")
    _touch(tmp_path, "/etc/OpenCL/vendors/rusticl.icd", "libRusticlOpenCL.so.1\n")

    mod = graphics.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_graphics_nvidia_hint_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _write_icd_json(
        tmp_path,
        "/usr/share/vulkan/icd.d/nvidia_icd.json",
        "libGLX_nvidia.so.0",
    )
    _touch(tmp_path, "/usr/lib32/libGLX_nvidia.so.0")

    mod = graphics.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
