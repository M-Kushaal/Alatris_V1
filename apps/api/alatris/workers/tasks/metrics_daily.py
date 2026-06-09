"""Nightly adoption-metrics rollup (Workstream F).

Persists today's adoption metrics (subscription count, suggestion totals, accept
rate) into ``metrics_daily`` so trends are queryable. The live snapshot stays at
``GET /v1/metrics/adoption``; this is the durable daily record.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from alatris.models.metric_daily import MetricDaily
from alatris.models.subscription import ConversationSubscription
from alatris.models.suggestion import ScopeSuggestion
from alatris.workers.celery_app import celery_app


async def _upsert_metric(session: AsyncSession, day: date, metric: str, value: float) -> None:
    existing = (
        await session.execute(
            select(MetricDaily).where(MetricDaily.date == day, MetricDaily.metric == metric)
        )
    ).scalar_one_or_none()
    if existing is not None:
        existing.value = value
    else:
        session.add(MetricDaily(date=day, metric=metric, value=value))


async def _rollup() -> dict[str, float]:
    from alatris.core.db import get_sessionmaker

    async with get_sessionmaker()() as session:
        try:
            subs = int(
                (
                    await session.execute(
                        select(func.count()).select_from(ConversationSubscription)
                    )
                ).scalar_one()
            )
            total = int(
                (
                    await session.execute(select(func.count()).select_from(ScopeSuggestion))
                ).scalar_one()
            )
            accepted = int(
                (
                    await session.execute(
                        select(func.count())
                        .select_from(ScopeSuggestion)
                        .where(ScopeSuggestion.status == "accepted")
                    )
                ).scalar_one()
            )
            decided = int(
                (
                    await session.execute(
                        select(func.count())
                        .select_from(ScopeSuggestion)
                        .where(ScopeSuggestion.status.in_(("accepted", "rejected")))
                    )
                ).scalar_one()
            )
            metrics: dict[str, float] = {
                "subscriptions": float(subs),
                "suggestions_total": float(total),
                "suggestion_accept_rate": (accepted / decided) if decided else 0.0,
            }
            day = datetime.now(UTC).date()
            for metric, value in metrics.items():
                await _upsert_metric(session, day, metric, value)
            await session.commit()
        except Exception:
            await session.rollback()
            raise
    return metrics


@celery_app.task(name="alatris.metrics_daily_rollup")  # type: ignore[untyped-decorator]
def metrics_daily_rollup() -> dict[str, float]:
    """Persist today's adoption metrics into metrics_daily."""
    return asyncio.run(_rollup())
