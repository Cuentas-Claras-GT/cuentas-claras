"""Modelos puros de dominio independientes de proveedores e infraestructura."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class PublicEntity:
    """Entidad pública sujeta a obligaciones de transparencia (multi-proveedor)."""

    entity_id: str
    name: str
    country: str
    portal_url: str
    provider_id: str
    provider_key: str
    base_url: str
    metadata: dict[str, str] = field(default_factory=dict)

    @property
    def muniportales_slug(self) -> str:
        """Compatibilidad hacia atrás para consumidores que aún leen el slug."""
        return self.provider_key


@dataclass(frozen=True)
class DiscoveredDocument:
    """Metadatos genéricos de un documento descubierto en cualquier proveedor."""

    entity_id: str
    provider_id: str
    numeral: str
    year: int
    month: int | None
    title_web: str
    source_url: str
    published_at: str | None
    doc_category: str = ""
    file_format: str = "pdf"


@dataclass(frozen=True)
class DownloadedDocument:
    """Evidencia inmutable de un documento descargado localmente."""

    document: DiscoveredDocument
    local_path: Path
    sha256: str
    file_size_bytes: int
    http_status: int


@dataclass(frozen=True)
class EntityProbeResult:
    """Resultado genérico de descubrir una entidad en un proveedor externo."""

    provider_id: str
    provider_key: str
    name: str
    region: str
    active: bool
    http_status: int
    doc_count_current_year: int
    years_available: tuple[str, ...]
    portal_url: str
    base_url: str


@dataclass(frozen=True)
class IngestionStats:
    """Resumen de resultados de una ejecución de ingesta."""

    discovered: int
    inserted: int
    updated: int
    unchanged: int

    def as_dict(self) -> dict[str, int]:
        """Convierte las estadísticas a un diccionario plano."""
        return {
            "discovered": self.discovered,
            "inserted": self.inserted,
            "updated": self.updated,
            "unchanged": self.unchanged,
        }
