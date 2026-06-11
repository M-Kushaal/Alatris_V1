"""Celery application wired to Redis as broker and result backend."""

from __future__ import annotations

from celery import Celery

from alatris.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "alatris",
    broker=settings.redis_url,
    backend=settings.redis_url,
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
)

# Discover tasks under alatris.workers.tasks.
celery_app.autodiscover_tasks(["alatris.workers.tasks"])

# Eagerly import task modules so tasks register even without a running worker
# (e.g. eager mode in tests).
# Google ongoing-sync tasks + self-registering beat schedules (Phase 4 §2.5).
from alatris.connectors.google import drive_sync as _gmail_drive  # noqa: E402,F401
from alatris.connectors.google import poll as _gmail_poll  # noqa: E402,F401
from alatris.workers.tasks import ping as _ping  # noqa: E402,F401
from alatris.workers.tasks import process_item as _process_item  # noqa: E402,F401
