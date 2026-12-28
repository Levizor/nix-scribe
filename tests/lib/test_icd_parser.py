import json

import pytest

from nix_scribe.lib.parsers.icd import parse_icd_json, parse_opencl_icd


def test_parse_icd_json_valid() -> None:
    content = json.dumps(
        {
            "file_format_version": "1.0.0",
            "ICD": {
                "library_path": "/usr/lib/libvulkan_radeon.so",
                "api_version": "1.3.274",
            },
        }
    )
    assert parse_icd_json(content) == {"library_path": "/usr/lib/libvulkan_radeon.so"}


def test_parse_icd_json_invalid_or_missing_fields() -> None:
    assert parse_icd_json("") == {}
    with pytest.raises(json.JSONDecodeError):
        parse_icd_json("{not valid json")
    with pytest.raises(ValueError, match="Expected top-level JSON object"):
        parse_icd_json("[]")
    assert parse_icd_json(json.dumps({"ICD": "not-a-dict"})) == {}
    assert parse_icd_json(json.dumps({"ICD": {"library_path": 123}})) == {}
    assert parse_icd_json(json.dumps({"ICD": {"library_path": "   "}})) == {}


def test_parse_opencl_icd_valid() -> None:
    assert parse_opencl_icd("libamdocl64.so\n") == {"library": "libamdocl64.so"}
    assert parse_opencl_icd("\n  /usr/lib/intel-opencl/libigdrcl.so  \nextra\n") == {
        "library": "/usr/lib/intel-opencl/libigdrcl.so"
    }


def test_parse_opencl_icd_empty() -> None:
    assert parse_opencl_icd("") == {}
    assert parse_opencl_icd("   \n\t\n") == {}
