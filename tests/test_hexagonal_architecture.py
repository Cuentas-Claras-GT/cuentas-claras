"""Pruebas unitarias para la arquitectura hexagonal y soporte multi-proveedor."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.adapters.persistence.db import init_db
from src.adapters.persistence.sqlite_repository import (
    SqliteDocumentRepository,
    SqliteEntityRepository,
)
from src.adapters.providers.muniportales import parse_doc_items
from src.adapters.providers.registry import InMemoryProviderRegistry, create_default_registry
from src.adapters.providers.transparenciamunicipal import extract_document_links
from src.application.discover_entities import DiscoverEntitiesUseCase
from src.application.ingest_documents import IngestDocumentsUseCase
from src.domain.models import (
    DiscoveredDocument,
    DownloadedDocument,
    EntityProbeResult,
    PublicEntity,
)


class FakeDocumentProvider:
    """Proveedor en memoria para probar el caso de uso sin red."""

    def __init__(self, provider_id: str, docs: list[DiscoveredDocument]) -> None:
        self._provider_id = provider_id
        self._docs = docs

    @property
    def provider_id(self) -> str:
        return self._provider_id

    @property
    def supported_numerals(self) -> frozenset[str]:
        return frozenset({"03", "04"})

    def discover_documents(
        self,
        entity: PublicEntity,
        numeral: str,
        target_years: set[int] | None = None,
    ) -> list[DiscoveredDocument]:
        _ = (entity, numeral)
        if target_years is None:
            return list(self._docs)
        return [d for d in self._docs if d.year in target_years]

    def download_document(
        self,
        doc: DiscoveredDocument,
        dest_dir: Path,
        force: bool = False,
    ) -> DownloadedDocument:
        _ = force
        dest_dir.mkdir(parents=True, exist_ok=True)
        local_path = dest_dir / "fake.pdf"
        local_path.write_bytes(b"%PDF-1.4 fake")
        return DownloadedDocument(
            document=doc,
            local_path=local_path,
            sha256="abc123",
            file_size_bytes=13,
            http_status=200,
        )


class FakeDiscoveryProvider:
    """Proveedor de descubrimiento en memoria."""

    @property
    def provider_id(self) -> str:
        return "custom-platform"

    def discover_entities(self) -> list[EntityProbeResult]:
        return [
            EntityProbeResult(
                provider_id="custom-platform",
                provider_key="antigua",
                name="Municipalidad de Antigua",
                region="Sacatepéquez",
                active=True,
                http_status=200,
                doc_count_current_year=4,
                years_available=("2026", "2025"),
                portal_url="https://antigua.example.org/",
                base_url="https://antigua.example.org/transparencia/",
            )
        ]

    def build_entity(self, probe: EntityProbeResult) -> PublicEntity:
        return PublicEntity(
            entity_id=f"gt-custom-{probe.provider_key}",
            name=probe.name,
            country="GT",
            portal_url=probe.portal_url,
            provider_id=probe.provider_id,
            provider_key=probe.provider_key,
            base_url=probe.base_url,
        )


class HexagonalArchitectureTests(unittest.TestCase):
    """Verifica desacoplamiento, multi-proveedor y persistencia SQLite."""

    def test_default_registry_includes_both_platforms(self) -> None:
        registry = create_default_registry()
        self.assertIn("muniportales", registry.list_document_providers())
        self.assertIn("transparenciamunicipal", registry.list_document_providers())
        self.assertIn("muniportales", registry.list_discovery_providers())
        self.assertIn("transparenciamunicipal", registry.list_discovery_providers())

    def test_ingest_and_discover_with_custom_provider_and_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "test.db"
            raw_dir = tmp_path / "raw"

            conn = init_db(db_path)
            entity_repo = SqliteEntityRepository(conn)
            doc_repo = SqliteDocumentRepository(conn)

            registry = InMemoryProviderRegistry()
            registry.register_discovery_provider(FakeDiscoveryProvider())

            discover_uc = DiscoverEntitiesUseCase(registry, entity_repo)
            probes = discover_uc.execute(provider_id="custom-platform", register=True)
            self.assertEqual(len(probes), 1)

            entity = entity_repo.get_entity("gt-custom-antigua")
            self.assertEqual(entity.provider_id, "custom-platform")

            fake_doc = DiscoveredDocument(
                entity_id=entity.entity_id,
                provider_id="custom-platform",
                numeral="03",
                year=2026,
                month=1,
                title_web="Directorio Enero 2026",
                source_url="https://antigua.example.org/dir-2026-01.pdf",
                published_at=None,
            )
            registry.register_document_provider(FakeDocumentProvider("custom-platform", [fake_doc]))

            ingest_uc = IngestDocumentsUseCase(registry, doc_repo, raw_dir)
            stats_first = ingest_uc.execute(entity=entity, numeral="03")
            self.assertEqual(stats_first.inserted, 1)

            stats_second = ingest_uc.execute(entity=entity, numeral="03")
            self.assertEqual(stats_second.unchanged, 1)
            conn.close()

    def test_parsers_produce_generic_discovered_documents(self) -> None:
        mp_html = (
            '<div class="doc-item"><span class="doc-name">Enero 2026</span>'
            '<span class="doc-meta">Publicado: 05/02/2026 10:00</span>'
            '<a class="view-btn" href="/docs/enero.pdf">Ver</a></div>'
        )
        mp_docs = parse_doc_items(
            html=mp_html,
            entity_id="gt-muni-quetzaltenango",
            numeral="03",
            fallback_year=2026,
            base_url="https://muniportales.org/quetzaltenango/",
        )
        self.assertEqual(len(mp_docs), 1)
        self.assertEqual(mp_docs[0].provider_id, "muniportales")

        tm_html = '<a href="/archivos/planilla-enero-2026.pdf">Planilla Enero 2026</a>'
        tm_docs = extract_document_links(
            html=tm_html,
            entity_id="gt-tm-ejemplo",
            numeral="04",
            base_url="https://transparenciamunicipal.org/ejemplo/",
        )
        self.assertEqual(len(tm_docs), 1)
        self.assertEqual(tm_docs[0].provider_id, "transparenciamunicipal")
        self.assertEqual(tm_docs[0].year, 2026)


if __name__ == "__main__":
    unittest.main()
