"""Test the celery ping task runs in eager mode."""

from __future__ import annotations

from alatris.workers.tasks.ping import ping


def test_ping_eager() -> None:
    """Calling the task synchronously returns 'pong'."""
    assert ping() == "pong"


def test_ping_apply_eager() -> None:
    """Dispatching via .apply() (eager) returns 'pong'."""
    result = ping.apply()
    assert result.get() == "pong"
    assert ping.name == "alatris.ping"
