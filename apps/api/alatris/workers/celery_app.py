"""Celery application wired to Redis as broker and result backend."""

from __future__ import annotations

from typing import Any

from celery import Celery
from celery.schedules import crontab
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

# Periodic tasks (run by `celery -A alatris.workers.celery_app beat`). crontab() is
# lazy — no broker connection at import, so this is safe in eager/test mode.
celery_app.conf.beat_schedule = {
    "nightly-refresh-all-views": {
        "task": "alatris.refresh_all_views",
        "schedule": crontab(hour=0, minute=0),  # 00:00 UTC
    },
    "nightly-metrics-rollup": {
        "task": "alatris.metrics_daily_rollup",
        "schedule": crontab(hour=1, minute=0),  # 01:00 UTC (after views)
    },
    "nightly-neo4j-reconcile": {
        "task": "alatris.reconcile_neo4j",
        "schedule": crontab(hour=2, minute=0),  # 02:00 UTC (after metrics)
    },
}

# Discover tasks under alatris.workers.tasks.
celery_app.autodiscover_tasks(["alatris.workers.tasks"])

# Eagerly import task modules so tasks register even without a running worker
# (e.g. eager mode in tests) and so beat can resolve the scheduled task names.
# Includes the Google + Microsoft ongoing-sync tasks + their self-registering beats.
from alatris.connectors.google import drive_sync as _gmail_drive  # noqa: E402,F401
from alatris.connectors.google import poll as _gmail_poll  # noqa: E402,F401
from alatris.connectors.msgraph import drive_sync as _msgraph_drive  # noqa: E402,F401
from alatris.connectors.msgraph import poll as _msgraph_poll  # noqa: E402,F401
from alatris.workers.tasks import backward_scan as _backward_scan  # noqa: E402,F401
from alatris.workers.tasks import metrics_daily as _metrics_daily  # noqa: E402,F401
from alatris.workers.tasks import ping as _ping  # noqa: E402,F401
from alatris.workers.tasks import process_item as _process_item  # noqa: E402,F401
from alatris.workers.tasks import reconcile as _reconcile  # noqa: E402,F401
from alatris.workers.tasks import refresh_views as _refresh_views  # noqa: E402,F401
