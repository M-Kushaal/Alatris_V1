"""WORKS_AT evidence gate (Workstream G bug 3)."""

from __future__ import annotations

from alatris.intelligence.graph_sync import employment_evidence
from alatris.models.entity import Entity


def _person(*, email: str | None = None, domain: str | None = None) -> Entity:
    meta: dict[str, str] = {}
    if email:
        meta["email"] = email
    if domain:
        meta["domain"] = domain
    return Entity(entity_type="person", name="Jane Doe", entity_metadata=meta)


def _company(*, domain: str | None = None) -> Entity:
    return Entity(
        entity_type="company",
        name="Apex Capital",
        entity_metadata={"domain": domain} if domain else {},
    )


def test_shared_domain_is_evidence() -> None:
    assert employment_evidence(
        _person(email="jane@apexcapital.com"), _company(domain="apexcapital.com")
    )
    assert employment_evidence(
        _person(domain="apexcapital.com"), _company(domain="apexcapital.com")
    )


def test_co_mention_without_shared_domain_is_not_evidence() -> None:
    # Different domain -> no employment edge.
    assert not employment_evidence(
        _person(email="jane@gmail.com"), _company(domain="apexcapital.com")
    )
    # Name-only person (no email/domain) co-mentioned with a company -> no edge.
    assert not employment_evidence(_person(), _company(domain="apexcapital.com"))
    # Company with no known domain -> no edge.
    assert not employment_evidence(_person(email="jane@apexcapital.com"), _company())
