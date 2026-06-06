"""A trivial health/connectivity task."""

from __future__ import annotations

from alatris.workers.celery_app import celery_app


@celery_app.task(name="alatris.ping")  # type: ignore[untyped-decorator]
def ping() -> str:
    """Return ``"pong"``. Used to verify worker wiring."""
    return "pong"
