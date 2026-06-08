"""SQLAlchemy ORM models.

Importing this package registers all models on :data:`Base.metadata`, which is
required for ``create_all`` (tests) and Alembic autogenerate.
"""

from __future__ import annotations

from alatris.models.alias import EntityAlias
from alatris.models.audit_log import AuditLog
from alatris.models.base import Base, JSONType, TimestampMixin
from alatris.models.chunk import Chunk
from alatris.models.connection import Connection
from alatris.models.coverage_gap import CoverageGap
from alatris.models.entity import Entity
from alatris.models.ingest_address import IngestAddress
from alatris.models.item import Item
from alatris.models.links import ItemEntityLink
from alatris.models.merge_suggestion import MergeSuggestion
from alatris.models.metric_daily import MetricDaily
from alatris.models.participant import DealParticipant
from alatris.models.query_log import QueryLog
from alatris.models.subscription import ConversationSubscription
from alatris.models.suggestion import ScopeSuggestion
from alatris.models.sync_state import SyncState
from alatris.models.views import ViewBuyerPipeline, ViewTermsheetMatrix, ViewTimeline

__all__ = [
    "Base",
    "JSONType",
    "TimestampMixin",
    "Item",
    "Entity",
    "ItemEntityLink",
    "MergeSuggestion",
    "Chunk",
    "EntityAlias",
    "ConversationSubscription",
    "DealParticipant",
    "QueryLog",
    "ScopeSuggestion",
    "SyncState",
    "AuditLog",
    "Connection",
    "CoverageGap",
    "IngestAddress",
    "MetricDaily",
    "ViewBuyerPipeline",
    "ViewTermsheetMatrix",
    "ViewTimeline",
]
