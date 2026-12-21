from __future__ import annotations

from typing import Optional

import pytest

from nix_scribe.lib.claims import ClaimRegistry
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.di import analyze_signature
from nix_scribe.lib.state import ScanState


class _ServiceA:
    pass


class _ServiceB:
    pass


def test_analyze_zero_arg_callable() -> None:
    def scan() -> str:
        return "ok"

    sig = analyze_signature(scan)
    assert sig.params == ()
    assert sig.requested_types == frozenset()
    assert sig.bind({}) == ([], {})


def test_bind_typed_params_in_arbitrary_order() -> None:
    def scan(b: _ServiceB, a: _ServiceA) -> None:
        pass

    svc_a = _ServiceA()
    svc_b = _ServiceB()
    sig = analyze_signature(scan)
    pos, kw = sig.bind({_ServiceA: svc_a, _ServiceB: svc_b})
    assert pos == []
    assert kw == {"a": svc_a, "b": svc_b}
    assert sig.requested_types == frozenset({_ServiceA, _ServiceB})


def test_bind_unwraps_optional_annotations() -> None:
    def scan(
        a: _ServiceA | None = None,
        b: Optional[_ServiceB] = None,
    ) -> None:
        pass

    svc_a = _ServiceA()
    sig = analyze_signature(scan)
    assert sig.bind({_ServiceA: svc_a}) == ([], {"a": svc_a})
    assert sig.bind({}) == ([], {})


def test_local_return_annotation_under_future_annotations() -> None:
    class LocalReturn:
        pass

    def scan(a: _ServiceA) -> LocalReturn | None:
        return None

    svc_a = _ServiceA()
    sig = analyze_signature(scan)
    assert sig.bind({_ServiceA: svc_a}) == ([], {"a": svc_a})


def test_non_di_param_with_default_is_omitted() -> None:
    def scan(a: _ServiceA, limit: int = 5) -> None:
        pass

    svc_a = _ServiceA()
    sig = analyze_signature(scan)
    assert sig.bind({_ServiceA: svc_a}) == ([], {"a": svc_a})


def test_missing_required_provider_raises_type_error() -> None:
    def scan(a: _ServiceA) -> None:
        pass

    sig = analyze_signature(scan)
    with pytest.raises(TypeError, match="Cannot inject required parameter 'a'"):
        sig.bind({})


def test_positional_only_parameter() -> None:
    def scan(a: _ServiceA, /, b: _ServiceB) -> None:
        pass

    svc_a = _ServiceA()
    svc_b = _ServiceB()
    sig = analyze_signature(scan)
    assert sig.bind({_ServiceA: svc_a, _ServiceB: svc_b}) == ([svc_a], {"b": svc_b})


def test_unannotated_name_fallbacks() -> None:
    def scan(context, state, claims) -> None:
        pass

    fallbacks = {
        "context": SystemContext,
        "state": ScanState,
        "claims": ClaimRegistry,
    }
    sig = analyze_signature(scan, name_fallbacks=fallbacks)
    assert sig.requested_types == frozenset({SystemContext, ScanState, ClaimRegistry})


def test_per_param_hint_resolution_ignores_other_unresolvable_param() -> None:
    def scan(a: _ServiceA, extra: MissingLocalType | None = None) -> None:  # type: ignore[name-defined]  # noqa: F821
        pass

    svc_a = _ServiceA()
    sig = analyze_signature(scan)
    assert sig.bind({_ServiceA: svc_a}) == ([], {"a": svc_a})


def test_unresolved_type_checking_annotation_uses_name_fallback() -> None:
    def scan(context: UnresolvedContextType) -> None:  # type: ignore[name-defined]  # noqa: F821
        pass

    sig = analyze_signature(scan, name_fallbacks={"context": SystemContext})
    assert sig.requested_types == frozenset({SystemContext})
