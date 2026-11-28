"""Adaptadores de persistencia para la capa de infraestructura."""

from __future__ import annotations

from src.adapters.persistence.sqlite_repository import (
    SqliteDocumentRepository,
    SqliteEntityRepository,
)

__all__ = [
    "SqliteDocumentRepository",
    "SqliteEntityRepository",
]
