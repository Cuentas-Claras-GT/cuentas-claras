"""Puertos (interfaces) de la arquitectura hexagonal."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from src.domain.models import (
    DiscoveredDocument,
    DownloadedDocument,
    EntityProbeResult,
    PublicEntity,
)


class DocumentProvider(Protocol):
    """Puerto de salida para descubrir y descargar documentos desde una plataforma."""

    @property
    def provider_id(self) -> str:
        """Identificador único del proveedor (ej. 'muniportales', 'transparenciamunicipal')."""
        ...

    @property
    def supported_numerals(self) -> frozenset[str]:
        """Numerales soportados por este proveedor."""
        ...

    def discover_documents(
        self,
        entity: PublicEntity,
        numeral: str,
        target_years: set[int] | None = None,
    ) -> list[DiscoveredDocument]:
        """Descubre los documentos publicados para una entidad y numeral."""
        ...

    def download_document(
        self,
        doc: DiscoveredDocument,
        dest_dir: Path,
        force: bool = False,
    ) -> DownloadedDocument:
        """Descarga un documento de forma idempotente y devuelve su evidencia."""
        ...


class EntityDiscoveryProvider(Protocol):
    """Puerto de salida para descubrir entidades activas en una plataforma."""

    @property
    def provider_id(self) -> str:
        """Identificador único del proveedor."""
        ...

    def discover_entities(self) -> list[EntityProbeResult]:
        """Escanea las entidades candidatas en la plataforma."""
        ...

    def build_entity(self, probe: EntityProbeResult) -> PublicEntity:
        """Construye un `PublicEntity` a partir de un resultado de sondeo activo."""
        ...


class ProviderRegistry(Protocol):
    """Puerto para resolver proveedores de documentos y descubrimiento por ID."""

    def get_document_provider(self, provider_id: str) -> DocumentProvider:
        """Devuelve el proveedor de documentos para `provider_id`."""
        ...

    def get_discovery_provider(self, provider_id: str) -> EntityDiscoveryProvider:
        """Devuelve el proveedor de descubrimiento para `provider_id`."""
        ...

    def list_document_providers(self) -> list[str]:
        """Lista los IDs de proveedores de documentos registrados."""
        ...

    def list_discovery_providers(self) -> list[str]:
        """Lista los IDs de proveedores de descubrimiento registrados."""
        ...


class EntityRepository(Protocol):
    """Puerto de persistencia para entidades públicas."""

    def get_entity(self, entity_id: str) -> PublicEntity:
        """Obtiene una entidad por su identificador."""
        ...

    def list_entities(self) -> list[PublicEntity]:
        """Lista todas las entidades registradas."""
        ...

    def upsert_entity(self, entity: PublicEntity, timestamp: str) -> None:
        """Inserta o actualiza una entidad pública."""
        ...

    def commit(self) -> None:
        """Confirma los cambios pendientes en el almacenamiento."""
        ...


class DocumentRepository(Protocol):
    """Puerto de persistencia para evidencia documental."""

    def upsert_document(self, evidence: DownloadedDocument) -> str:
        """Inserta o actualiza un documento; devuelve 'inserted', 'updated' o 'unchanged'."""
        ...

    def commit(self) -> None:
        """Confirma los cambios pendientes en el almacenamiento."""
        ...
