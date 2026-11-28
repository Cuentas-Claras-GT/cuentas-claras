"""Consultas SQL para la API de visualización LAIP."""

from __future__ import annotations

import sqlite3
from typing import TypedDict

from src.domain.normalize import normalize_text, parse_period_text


class PeriodStat(TypedDict):
    """Resumen por período del directorio."""

    period: str
    employee_count: int
    org_unit_count: int
    document_id: int
    title_web: str
    source_url: str


def detect_discrepancy(
    title_web: str,
    doc_year: int,
    doc_month: int | None,
    period_inside_pdf: str | None,
) -> str | None:
    """Detecta discrepancia entre el período anunciado en web y el PDF interno."""
    if not period_inside_pdf:
        return None
    web_year, web_month, web_period = parse_period_text(title_web, fallback_year=doc_year)
    if web_period is None and web_year is not None and doc_month is not None:
        web_period = f"{web_year:04d}-{doc_month:02d}"
    if web_month is None and doc_month is not None:
        web_period = f"{doc_year:04d}-{doc_month:02d}"
    if web_period and web_period != period_inside_pdf:
        return f"Título web indica {web_period}, PDF interno indica {period_inside_pdf}"
    return None


def query_entities(conn: sqlite3.Connection) -> list[dict[str, object]]:
    """Lista todas las entidades registradas."""
    rows = conn.execute(
        "SELECT id, name, country, portal_url, muniportales_slug FROM entities ORDER BY name"
    ).fetchall()
    return [dict(row) for row in rows]


def query_summary(conn: sqlite3.Connection, entity_id: str) -> dict[str, object]:
    """Devuelve estadísticas generales, períodos disponibles y alertas de auditoría."""
    entity_row = conn.execute(
        "SELECT id, name, country, portal_url FROM entities WHERE id = ?",
        (entity_id,),
    ).fetchone()
    if entity_row is None:
        return {"error": f"Entidad no encontrada: {entity_id}"}

    period_rows = conn.execute(
        """
        SELECT
            de.period,
            COUNT(*) AS employee_count,
            COUNT(DISTINCT de.org_unit_id) AS org_unit_count,
            d.id AS document_id,
            d.title_web,
            d.source_url
        FROM directory_entries de
        JOIN documents d ON d.id = de.document_id
        WHERE de.entity_id = ? AND de.period IS NOT NULL
        GROUP BY de.period, d.id
        ORDER BY de.period DESC
        """,
        (entity_id,),
    ).fetchall()

    periods: list[PeriodStat] = [
        {
            "period": str(r["period"]),
            "employee_count": int(r["employee_count"]),
            "org_unit_count": int(r["org_unit_count"]),
            "document_id": int(r["document_id"]),
            "title_web": str(r["title_web"]),
            "source_url": str(r["source_url"]),
        }
        for r in period_rows
    ]

    people_count_row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM people WHERE entity_id = ?",
        (entity_id,),
    ).fetchone()
    org_count_row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM org_units WHERE entity_id = ?",
        (entity_id,),
    ).fetchone()
    doc_rows = conn.execute(
        """
        SELECT id, year, month, title_web, source_url, period_inside_pdf, parse_status
        FROM documents
        WHERE entity_id = ? AND numeral = '03'
        ORDER BY year DESC, month DESC, id DESC
        """,
        (entity_id,),
    ).fetchall()

    alerts: list[dict[str, object]] = []
    for doc in doc_rows:
        discrepancy = detect_discrepancy(
            str(doc["title_web"]),
            int(doc["year"]),
            int(doc["month"]) if doc["month"] is not None else None,
            str(doc["period_inside_pdf"]) if doc["period_inside_pdf"] else None,
        )
        if discrepancy:
            alerts.append(
                {
                    "type": "period_mismatch",
                    "document_id": int(doc["id"]),
                    "title_web": str(doc["title_web"]),
                    "message": discrepancy,
                    "source_url": str(doc["source_url"]),
                }
            )
        if doc["parse_status"] in {"needs_ocr", "error"}:
            alerts.append(
                {
                    "type": str(doc["parse_status"]),
                    "document_id": int(doc["id"]),
                    "title_web": str(doc["title_web"]),
                    "message": f"Estado de extracción: {doc['parse_status']}",
                    "source_url": str(doc["source_url"]),
                }
            )

    return {
        "entity": dict(entity_row),
        "unique_people": int(people_count_row["cnt"]) if people_count_row else 0,
        "unique_org_units": int(org_count_row["cnt"]) if org_count_row else 0,
        "documents_count": len(doc_rows),
        "periods": periods,
        "alerts": alerts,
    }


def _resolve_default_period(conn: sqlite3.Connection, entity_id: str) -> str | None:
    row = conn.execute(
        """
        SELECT MAX(period) AS latest
        FROM directory_entries
        WHERE entity_id = ? AND period IS NOT NULL
        """,
        (entity_id,),
    ).fetchone()
    if row is None or row["latest"] is None:
        return None
    return str(row["latest"])


def query_employees(
    conn: sqlite3.Connection,
    entity_id: str,
    period: str | None,
    org_unit_id: int | None,
    search: str,
    limit: int,
    offset: int,
) -> dict[str, object]:
    """Consulta paginada de empleados con trazabilidad directa a documento y página."""
    active_period = period or _resolve_default_period(conn, entity_id)
    if active_period is None:
        return {"period": None, "total": 0, "items": []}

    where_clauses = ["de.entity_id = ?", "de.period = ?"]
    params: list[object] = [entity_id, active_period]

    if org_unit_id is not None:
        where_clauses.append("de.org_unit_id = ?")
        params.append(org_unit_id)

    norm_search = normalize_text(search)
    if norm_search:
        like_term = f"%{norm_search}%"
        where_clauses.append(
            "(p.normalized_name LIKE ? OR de.normalized_role LIKE ? OR ou.normalized_name LIKE ?)"
        )
        params.extend([like_term, like_term, like_term])

    where_sql = " AND ".join(where_clauses)
    total_row = conn.execute(
        f"""
        SELECT COUNT(*) AS cnt
        FROM directory_entries de
        JOIN people p ON p.id = de.person_id
        JOIN org_units ou ON ou.id = de.org_unit_id
        WHERE {where_sql}
        """,
        params,
    ).fetchone()
    total = int(total_row["cnt"]) if total_row else 0

    rows = conn.execute(
        f"""
        SELECT
            de.id,
            de.person_id,
            de.org_unit_id,
            de.period,
            de.row_number,
            de.page_number,
            de.raw_name,
            de.raw_role,
            de.raw_org_unit,
            de.office_address,
            de.phone,
            de.extension,
            de.mobile,
            de.email,
            d.id AS document_id,
            d.title_web,
            d.source_url,
            d.sha256
        FROM directory_entries de
        JOIN people p ON p.id = de.person_id
        JOIN org_units ou ON ou.id = de.org_unit_id
        JOIN documents d ON d.id = de.document_id
        WHERE {where_sql}
        ORDER BY de.raw_name ASC
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    return {
        "period": active_period,
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [dict(r) for r in rows],
    }


def query_org_units(
    conn: sqlite3.Connection,
    entity_id: str,
    period: str | None,
) -> dict[str, object]:
    """Lista dependencias municipales con su cantidad de empleados en el período."""
    active_period = period or _resolve_default_period(conn, entity_id)
    if active_period is None:
        return {"period": None, "items": []}

    rows = conn.execute(
        """
        SELECT
            ou.id,
            ou.normalized_name,
            ou.raw_name_latest AS name,
            COUNT(*) AS employee_count
        FROM directory_entries de
        JOIN org_units ou ON ou.id = de.org_unit_id
        WHERE de.entity_id = ? AND de.period = ?
        GROUP BY ou.id
        ORDER BY employee_count DESC, ou.raw_name_latest ASC
        """,
        (entity_id, active_period),
    ).fetchall()
    return {"period": active_period, "items": [dict(r) for r in rows]}


def _fetch_period_snapshot(
    conn: sqlite3.Connection,
    entity_id: str,
    period: str,
) -> dict[int, dict[str, object]]:
    rows = conn.execute(
        """
        SELECT
            de.person_id,
            de.raw_name,
            de.raw_role,
            de.normalized_role,
            de.org_unit_id,
            de.raw_org_unit,
            de.page_number,
            d.source_url,
            d.title_web
        FROM directory_entries de
        JOIN documents d ON d.id = de.document_id
        WHERE de.entity_id = ? AND de.period = ?
        ORDER BY de.id ASC
        """,
        (entity_id, period),
    ).fetchall()
    return {int(row["person_id"]): dict(row) for row in rows}


def query_turnover(
    conn: sqlite3.Connection,
    entity_id: str,
    from_period: str,
    to_period: str,
) -> dict[str, object]:
    """Calcula ingresos, salidas y cambios de puesto/dependencia entre dos períodos."""
    prev_map = _fetch_period_snapshot(conn, entity_id, from_period)
    curr_map = _fetch_period_snapshot(conn, entity_id, to_period)

    prev_ids = set(prev_map)
    curr_ids = set(curr_map)

    entered = [
        curr_map[pid]
        for pid in sorted(curr_ids - prev_ids, key=lambda i: str(curr_map[i]["raw_name"]))
    ]
    exited = [
        prev_map[pid]
        for pid in sorted(prev_ids - curr_ids, key=lambda i: str(prev_map[i]["raw_name"]))
    ]

    changed: list[dict[str, object]] = []
    for pid in sorted(prev_ids & curr_ids, key=lambda i: str(curr_map[i]["raw_name"])):
        before = prev_map[pid]
        after = curr_map[pid]
        if (
            before["normalized_role"] != after["normalized_role"]
            or before["org_unit_id"] != after["org_unit_id"]
        ):
            changed.append(
                {
                    "person_id": pid,
                    "raw_name": after["raw_name"],
                    "from_role": before["raw_role"],
                    "to_role": after["raw_role"],
                    "from_org_unit": before["raw_org_unit"],
                    "to_org_unit": after["raw_org_unit"],
                    "source_url": after["source_url"],
                    "page_number": after["page_number"],
                }
            )

    return {
        "from_period": from_period,
        "to_period": to_period,
        "summary": {
            "from_count": len(prev_ids),
            "to_count": len(curr_ids),
            "retained_count": len(prev_ids & curr_ids),
            "entered_count": len(entered),
            "exited_count": len(exited),
            "changed_count": len(changed),
        },
        "entered": entered,
        "exited": exited,
        "changed": changed,
    }


def query_documents(conn: sqlite3.Connection, entity_id: str) -> dict[str, object]:
    """Lista los documentos descargados con su estado de auditoría y hash SHA-256."""
    rows = conn.execute(
        """
        SELECT
            id, numeral, year, month, title_web, source_url,
            published_at, captured_at, file_size_bytes, sha256,
            period_inside_pdf, updated_inside_pdf, extraction_method,
            parse_status, row_count, notes
        FROM documents
        WHERE entity_id = ?
        ORDER BY year DESC, month DESC, id DESC
        """,
        (entity_id,),
    ).fetchall()

    items: list[dict[str, object]] = []
    for r in rows:
        item = dict(r)
        item["discrepancy"] = detect_discrepancy(
            str(r["title_web"]),
            int(r["year"]),
            int(r["month"]) if r["month"] is not None else None,
            str(r["period_inside_pdf"]) if r["period_inside_pdf"] else None,
        )
        items.append(item)

    return {"items": items}
