"""Implementación SQLite de los puertos `EntityRepository` y `DocumentRepository`."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from src.domain.models import DownloadedDocument, PublicEntity


def row_to_public_entity(row: sqlite3.Row) -> PublicEntity:
    """Convierte una fila de la tabla `entities` en un `PublicEntity`."""
    keys = row.keys()
    provider_id = (
        str(row["provider_id"]) if "provider_id" in keys and row["provider_id"] else "muniportales"
    )
    provider_key = (
        str(row["provider_key"])
        if "provider_key" in keys and row["provider_key"]
        else str(row["muniportales_slug"])
    )
    base_url = (
        str(row["base_url"])
        if "base_url" in keys and row["base_url"]
        else f"https://muniportales.org/{provider_key}/decreto-57-2008/"
    )
    return PublicEntity(
        entity_id=str(row["id"]),
        name=str(row["name"]),
        country=str(row["country"]),
        portal_url=str(row["portal_url"]),
        provider_id=provider_id,
        provider_key=provider_key,
        base_url=base_url,
    )


class SqliteEntityRepository:
    """Repositorio SQLite de entidades públicas."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get_entity(self, entity_id: str) -> PublicEntity:
        row = self._conn.execute(
            """
            SELECT id, name, country, portal_url, muniportales_slug,
                   provider_id, provider_key, base_url
            FROM entities
            WHERE id = ?
            """,
            (entity_id,),
        ).fetchone()
        if row is None:
            msg = f"Entidad no registrada en SQLite: {entity_id!r}"
            raise KeyError(msg)
        return row_to_public_entity(row)

    def list_entities(self) -> list[PublicEntity]:
        rows = self._conn.execute(
            """
            SELECT id, name, country, portal_url, muniportales_slug,
                   provider_id, provider_key, base_url
            FROM entities
            ORDER BY id
            """
        ).fetchall()
        return [row_to_public_entity(row) for row in rows]

    def upsert_entity(self, entity: PublicEntity, timestamp: str) -> None:
        self._conn.execute(
            """
            INSERT INTO entities (
                id, name, country, portal_url, muniportales_slug,
                provider_id, provider_key, base_url, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                country = excluded.country,
                portal_url = excluded.portal_url,
                muniportales_slug = excluded.muniportales_slug,
                provider_id = excluded.provider_id,
                provider_key = excluded.provider_key,
                base_url = excluded.base_url
            """,
            (
                entity.entity_id,
                entity.name,
                entity.country,
                entity.portal_url,
                entity.provider_key,
                entity.provider_id,
                entity.provider_key,
                entity.base_url,
                timestamp,
            ),
        )

    def commit(self) -> None:
        self._conn.commit()


class SqliteDocumentRepository:
    """Repositorio SQLite de evidencia documental."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def upsert_document(self, evidence: DownloadedDocument) -> str:
        doc = evidence.document
        now = datetime.now(UTC).isoformat()
        rel_path = str(evidence.local_path)
        existing = self._conn.execute(
            "SELECT id, sha256 FROM documents WHERE entity_id = ? AND source_url = ?",
            (doc.entity_id, doc.source_url),
        ).fetchone()

        if existing is None:
            self._conn.execute(
                """
                INSERT INTO documents (
                    entity_id, provider_id, numeral, doc_category, year, month,
                    title_web, source_url, published_at, captured_at,
                    file_size_bytes, sha256, local_path, http_status, parse_status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
                """,
                (
                    doc.entity_id,
                    doc.provider_id,
                    doc.numeral,
                    doc.doc_category,
                    doc.year,
                    doc.month,
                    doc.title_web,
                    doc.source_url,
                    doc.published_at,
                    now,
                    evidence.file_size_bytes,
                    evidence.sha256,
                    rel_path,
                    evidence.http_status,
                ),
            )
            return "inserted"

        prev_sha: str | None = existing["sha256"]
        if prev_sha == evidence.sha256:
            self._conn.execute(
                """
                UPDATE documents
                SET provider_id = ?, doc_category = ?, title_web = ?,
                    published_at = ?, local_path = ?, http_status = ?
                WHERE id = ?
                """,
                (
                    doc.provider_id,
                    doc.doc_category,
                    doc.title_web,
                    doc.published_at,
                    rel_path,
                    evidence.http_status,
                    existing["id"],
                ),
            )
            return "unchanged"

        notes = f"Archivo actualizado en origen; sha256 anterior={prev_sha}"
        self._conn.execute(
            """
            UPDATE documents
            SET provider_id = ?, doc_category = ?, title_web = ?, published_at = ?,
                captured_at = ?, file_size_bytes = ?, sha256 = ?, local_path = ?,
                http_status = ?, parse_status = 'pending', notes = ?
            WHERE id = ?
            """,
            (
                doc.provider_id,
                doc.doc_category,
                doc.title_web,
                doc.published_at,
                now,
                evidence.file_size_bytes,
                evidence.sha256,
                rel_path,
                evidence.http_status,
                notes,
                existing["id"],
            ),
        )
        return "updated"

    def commit(self) -> None:
        self._conn.commit()
