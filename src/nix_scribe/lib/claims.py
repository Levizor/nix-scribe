"""Generic, domain-agnostic typed resource claim registry."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TypeVar, cast

logger = logging.getLogger(__name__)


class Claim:
    """Base marker for typed, hashable resource claims.

    Subclasses should be frozen dataclasses so instances can be stored in sets
    and used as dictionary keys.
    """


@dataclass(frozen=True, slots=True)
class PackageClaim(Claim):
    """Claims a Nixpkgs package attribute managed by a specialized module."""

    attribute: str


T = TypeVar("T", bound=Claim)


class ClaimRegistry:
    """Type-indexed store of resources claimed by earlier scanners."""

    def __init__(self) -> None:
        self._claims: dict[type[Claim], dict[Claim, set[str]]] = {}

    def add(self, *items: Claim, by: str = "unknown") -> None:
        """Records one or more typed claims attributed to a scanner name."""
        for item in items:
            if not isinstance(item, Claim):
                raise TypeError(
                    f"Expected Claim instance, got {type(item).__name__}: {item!r}"
                )
            bucket = self._claims.setdefault(type(item), {})
            bucket.setdefault(item, set()).add(by)
            logger.debug("Claim %r registered by %s", item, by)

    def of_type(self, claim_type: type[T]) -> frozenset[T]:
        """Returns all claimed instances of the exact claim type."""
        bucket = self._claims.get(claim_type)
        if not bucket:
            return frozenset()
        return frozenset(cast(dict[T, set[str]], bucket))

    def is_claimed(self, item: Claim) -> bool:
        """Returns True if the given claim instance has been registered."""
        return item in self._claims.get(type(item), ())

    def claimed_by(self, item: Claim) -> frozenset[str]:
        """Returns the set of scanner names that claimed the given item."""
        return frozenset(self._claims.get(type(item), {}).get(item, ()))

    def remove_by(self, scanner_name: str) -> None:
        """Removes claims attributed solely to scanner_name (used after post-scan filtering)."""
        empty_types: list[type[Claim]] = []
        for claim_type, bucket in self._claims.items():
            to_drop = [
                item
                for item, owners in bucket.items()
                if scanner_name in owners
                and (owners.discard(scanner_name) or not owners)
            ]
            for item in to_drop:
                del bucket[item]
            if not bucket:
                empty_types.append(claim_type)
        for claim_type in empty_types:
            del self._claims[claim_type]

    def clear(self) -> None:
        """Removes all recorded claims."""
        self._claims.clear()

    def __len__(self) -> int:
        return sum(len(bucket) for bucket in self._claims.values())

    def __bool__(self) -> bool:
        return any(self._claims.values())
