"""Caso de uso: ingesta idempotente de documentos desde cualquier proveedor."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from src.domain.models import DiscoveredDocument, DownloadedDocument, IngestionStats, PublicEntity
from src.domain.ports import DocumentRepository, ProviderRegistry


def select_documents_with_limit(
    discovered: list[DiscoveredDocument],
    limit: int | None,
) -> list[DiscoveredDocument]:
    """Aplica un límite opcional equilibrando entre años disponibles (más recientes primero)."""
    if limit is None or limit <= 0 or len(discovered) <= limit:
        return discovered

    by_year: dict[int, list[DiscoveredDocument]] = {}
    for doc in discovered:
        by_year.setdefault(doc.year, []).append(doc)

    if len(by_year) <= 1:
        return discovered[-limit:]

    per_year = max(1, limit // len(by_year))
    selected: list[DiscoveredDocument] = []
    for yr in sorted(by_year.keys(), reverse=True):
        selected.extend(by_year[yr][-per_year:])
    return selected[:limit]


class IngestDocumentsUseCase:
    """Orquesta el descubrimiento, descarga y persistencia de evidencia documental."""

    def __init__(
        self,
        provider_registry: ProviderRegistry,
        document_repo: DocumentRepository,
        raw_dir: Path,
        download_workers: int = 8,
    ) -> None:
        self._registry = provider_registry
        self._document_repo = document_repo
        self._raw_dir = raw_dir
        self._download_workers = max(1, download_workers)

    def _dest_dir_for(self, doc: DiscoveredDocument) -> Path:
        dest_dir = self._raw_dir / doc.entity_id / doc.numeral
        if doc.doc_category:
            dest_dir = dest_dir / doc.doc_category
        return dest_dir / str(doc.year)

    def execute(
        self,
        entity: PublicEntity,
        numeral: str,
        target_years: set[int] | None = None,
        limit: int | None = None,
        force_download: bool = False,
    ) -> IngestionStats:
        """Ejecuta la ingesta para una entidad y numeral usando su proveedor configurado."""
        provider = self._registry.get_document_provider(entity.provider_id)
        if numeral not in provider.supported_numerals:
            msg = f"Numeral {numeral!r} no soportado por el proveedor {provider.provider_id!r}"
            raise ValueError(msg)

        discovered = provider.discover_documents(
            entity=entity,
            numeral=numeral,
            target_years=target_years,
        )
        selected = select_documents_with_limit(discovered, limit)

        # Descarga paralela (I/O-bound) y escritura secuencial en un único escritor SQLite.
        downloaded: list[DownloadedDocument] = []
        if len(selected) <= 1 or self._download_workers == 1:
            for doc in selected:
                downloaded.append(
                    provider.download_document(
                        doc, dest_dir=self._dest_dir_for(doc), force=force_download
                    )
                )
        else:
            max_workers = min(self._download_workers, len(selected))
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = [
                    pool.submit(
                        provider.download_document,
                        doc,
                        self._dest_dir_for(doc),
                        force_download,
                    )
                    for doc in selected
                ]
                for future in as_completed(futures):
                    downloaded.append(future.result())

        counts = {"inserted": 0, "updated": 0, "unchanged": 0}
        for evidence in downloaded:
            outcome = self._document_repo.upsert_document(evidence)
            counts[outcome] += 1

        self._document_repo.commit()
        return IngestionStats(
            discovered=len(selected),
            inserted=counts["inserted"],
            updated=counts["updated"],
            unchanged=counts["unchanged"],
        )
