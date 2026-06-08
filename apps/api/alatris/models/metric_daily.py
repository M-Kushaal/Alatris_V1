"""MetricDaily model: daily adoption instrumentation (Phase 4)."""

from __future__ import annotations

from datetime import date as date_type

from sqlalchemy import Date, Float, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from alatris.models.base import Base, TimestampMixin


class MetricDaily(TimestampMixin, Base):
    """One numeric metric value for a given day."""

    __tablename__ = "metrics_daily"
    __table_args__ = (UniqueConstraint("date", "metric", name="uq_metrics_daily_date_metric"),)

    date: Mapped[date_type] = mapped_column(Date, nullable=False)
    metric: Mapped[str] = mapped_column(String, nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
