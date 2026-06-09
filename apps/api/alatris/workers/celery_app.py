"""Celery application wired to Redis as broker and result backend."""

from __future__ import annotations

from typing import Any

from celery import Celery
from celery.signals import task_postrun, task_prerun, worker_process_init

from alatris.core.config import get_settings
from alatris.core.obs import configure_logging, init_sentry, task_id_var

settings = get_settings()


@worker_process_init.connect  # type: ignore[untyped-decorator]
def _init_worker(**_kwargs: Any) -> None:
    """Structured logging + optional Sentry in each worker process."""
    configure_logging()
    init_sentry("worker")


@task_prerun.connect  # type: ignore[untyped-decorator]
def _bind_task_id(task_id: str | None = None, **_kwargs: Any) -> None:
    task_id_var.set(task_id)


@task_postrun.connect  # type: ignore[untyped-decorator]
def _clear_task_id(**_kwargs: Any) -> None:
    task_id_var.set(None)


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
from alatris.workers.tasks import ping as _ping  # noqa: E402,F401
from alatris.workers.tasks import process_item as _process_item  # noqa: E402,F401
