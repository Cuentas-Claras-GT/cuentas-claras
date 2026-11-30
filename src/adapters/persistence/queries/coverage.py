"""Consulta nacional de cobertura y estado de procesamiento por municipalidad."""

from __future__ import annotations

import sqlite3


def classify_entity_coverage(
    total_docs: int,
    parsed_docs: int,
    docs_recent: int,
) -> str:
    """Clasifica una municipalidad en actualizada, sin_procesar, desactualizada o sin_datos."""
    if total_docs == 0:
        return "sin_datos"
    if docs_recent == 0:
        return "desactualizada"
    if parsed_docs == 0 or (parsed_docs / total_docs) < 0.35:
        return "sin_procesar"
    return "actualizada"


def query_national_coverage(conn: sqlite3.Connection) -> dict[str, object]:
    """Devuelve el estado de cobertura y procesamiento de todas las municipalidades."""
    rows = conn.execute(
        """
        SELECT
            e.id AS entity_id,
            e.name,
            e.provider_id,
            e.portal_url,
            COUNT(d.id) AS total_docs,
            SUM(CASE WHEN d.parse_status = 'parsed' THEN 1 ELSE 0 END) AS parsed_docs,
            SUM(CASE WHEN d.parse_status = 'needs_ocr' THEN 1 ELSE 0 END) AS needs_ocr_docs,
            SUM(CASE WHEN d.parse_status = 'error' THEN 1 ELSE 0 END) AS error_docs,
            SUM(CASE WHEN d.parse_status = 'pending' THEN 1 ELSE 0 END) AS pending_docs,
            SUM(CASE WHEN d.year >= 2025 THEN 1 ELSE 0 END) AS docs_recent,
            MAX(d.year) AS latest_year
        FROM entities e
        LEFT JOIN documents d ON d.entity_id = e.id
        GROUP BY e.id
        ORDER BY e.name ASC
        """
    ).fetchall()

    items: list[dict[str, object]] = []
    counts = {"actualizada": 0, "sin_procesar": 0, "desactualizada": 0, "sin_datos": 0}

    for row in rows:
        total = int(row["total_docs"] or 0)
        parsed = int(row["parsed_docs"] or 0)
        needs_ocr = int(row["needs_ocr_docs"] or 0)
        errors = int(row["error_docs"] or 0)
        pending = int(row["pending_docs"] or 0)
        recent = int(row["docs_recent"] or 0)
        latest_year = int(row["latest_year"]) if row["latest_year"] is not None else None
        status = classify_entity_coverage(total, parsed, recent)
        counts[status] += 1
        parsed_pct = round((parsed / total) * 100.0, 1) if total > 0 else 0.0

        items.append(
            {
                "entity_id": str(row["entity_id"]),
                "name": str(row["name"]),
                "provider_id": str(row["provider_id"]),
                "portal_url": str(row["portal_url"]),
                "total_docs": total,
                "parsed_docs": parsed,
                "needs_ocr_docs": needs_ocr,
                "error_docs": errors,
                "pending_docs": pending,
                "docs_recent": recent,
                "latest_year": latest_year,
                "parsed_pct": parsed_pct,
                "status": status,
            }
        )

    return {
        "total_entities": len(items),
        "summary": counts,
        "entities": items,
    }
