"""Authentication / authorization dependencies.

STUB for Phase 0: these dependencies are intentionally no-op pass-throughs.
They establish the call-site contract (routers depend on a principal and on
deal-level access checks) so that real auth can be added later without changing
router signatures. No tokens are validated and no access is denied here.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Principal:
    """A minimal authenticated principal.

    In Phase 0 this is a fixed anonymous/system principal. A real
    implementation would populate these fields from a validated JWT.
    """

    subject: str = "phase0-system"
    workspace_id: str | None = None


async def get_current_principal() -> Principal:
    """Return the current principal.

    STUB: always returns a fixed system principal in Phase 0. Replace with
    real JWT verification (using ``settings.jwt_secret``) in a later phase.
    """
    return Principal()


async def require_deal_access(deal_id: str) -> str:
    """Authorize access to a deal and return its id unchanged.

    STUB: a no-op pass-through in Phase 0 that performs no access checks.
    Replace with a real workspace/role check in a later phase.
    """
    return deal_id
