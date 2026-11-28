"""Capa de dominio: modelos puros y puertos (interfaces)."""

from __future__ import annotations

from src.domain.models import (
    DiscoveredDocument,
    DownloadedDocument,
    EntityProbeResult,
    IngestionStats,
    PublicEntity,
)
from src.domain.ports import (
    DocumentProvider,
    DocumentRepository,
    EntityDiscoveryProvider,
    EntityRepository,
    ProviderRegistry,
)

__all__ = [
    "DiscoveredDocument",
    "DocumentProvider",
    "DocumentRepository",
    "DownloadedDocument",
    "EntityDiscoveryProvider",
    "EntityProbeResult",
    "EntityRepository",
    "IngestionStats",
    "ProviderRegistry",
    "PublicEntity",
]
