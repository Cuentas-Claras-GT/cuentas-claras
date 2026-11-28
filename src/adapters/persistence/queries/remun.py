"""Consultas SQL para remuneraciones (Numeral 04) y ficha unificada de persona."""

from __future__ import annotations

import sqlite3

from src.domain.normalize import normalize_text
from src.domain.settings import get_renglon_label


def _resolve_default_remun_period(conn: sqlite3.Connection, entity_id: str) -> str | None:
    row = conn.execute(
        """
        SELECT MAX(period) AS latest
        FROM remuneration_entries
        WHERE entity_id = ? AND period IS NOT NULL
        """,
        (entity_id,),
    ).fetchone()
    if row is None or row["latest"] is None:
        return None
    return str(row["latest"])


def query_remuneration_summary(
    conn: sqlite3.Connection,
    entity_id: str,
    period: str | None,
) -> dict[str, object]:
    """Devuelve resumen de gasto en planilla y dietas por período y renglón."""
    period_rows = conn.execute(
        """
        SELECT
            period,
            COUNT(*) AS entry_count,
            COUNT(DISTINCT person_id) AS unique_people,
            ROUND(SUM(total_income_gtq), 2) AS total_income_gtq,
            ROUND(SUM(net_pay_gtq), 2) AS net_pay_gtq
        FROM remuneration_entries
        WHERE entity_id = ? AND period IS NOT NULL
        GROUP BY period
        ORDER BY period DESC
        """,
        (entity_id,),
    ).fetchall()

    active_period = period or _resolve_default_remun_period(conn, entity_id)
    if active_period is None:
        return {
            "period": None,
            "periods": [],
            "totals": {
                "entry_count": 0,
                "unique_people": 0,
                "total_income_gtq": 0.0,
                "total_deductions_gtq": 0.0,
                "net_pay_gtq": 0.0,
                "dietas_gtq": 0.0,
                "viaticos_gtq": 0.0,
            },
            "by_renglon": [],
            "by_record_type": [],
        }

    totals_row = conn.execute(
        """
        SELECT
            COUNT(*) AS entry_count,
            COUNT(DISTINCT person_id) AS unique_people,
            ROUND(COALESCE(SUM(total_income_gtq), 0), 2) AS total_income_gtq,
            ROUND(COALESCE(SUM(total_deductions_gtq), 0), 2) AS total_deductions_gtq,
            ROUND(COALESCE(SUM(net_pay_gtq), 0), 2) AS net_pay_gtq,
            ROUND(COALESCE(SUM(dietas_gtq), 0), 2) AS dietas_gtq,
            ROUND(COALESCE(SUM(viaticos_gtq), 0), 2) AS viaticos_gtq
        FROM remuneration_entries
        WHERE entity_id = ? AND period = ?
        """,
        (entity_id, active_period),
    ).fetchone()

    renglon_rows = conn.execute(
        """
        SELECT
            renglon,
            COUNT(*) AS entry_count,
            ROUND(COALESCE(SUM(total_income_gtq), 0), 2) AS total_income_gtq,
            ROUND(COALESCE(SUM(net_pay_gtq), 0), 2) AS net_pay_gtq
        FROM remuneration_entries
        WHERE entity_id = ? AND period = ?
        GROUP BY renglon
        ORDER BY total_income_gtq DESC
        """,
        (entity_id, active_period),
    ).fetchall()

    by_renglon: list[dict[str, object]] = []
    for row in renglon_rows:
        item = dict(row)
        item["renglon_label"] = get_renglon_label(str(row["renglon"]))
        by_renglon.append(item)

    type_rows = conn.execute(
        """
        SELECT
            record_type,
            COUNT(*) AS entry_count,
            ROUND(COALESCE(SUM(total_income_gtq), 0), 2) AS total_income_gtq,
            ROUND(COALESCE(SUM(net_pay_gtq), 0), 2) AS net_pay_gtq
        FROM remuneration_entries
        WHERE entity_id = ? AND period = ?
        GROUP BY record_type
        ORDER BY total_income_gtq DESC
        """,
        (entity_id, active_period),
    ).fetchall()

    return {
        "period": active_period,
        "periods": [dict(r) for r in period_rows],
        "totals": dict(totals_row) if totals_row else {},
        "by_renglon": by_renglon,
        "by_record_type": [dict(r) for r in type_rows],
    }


def query_remunerations(
    conn: sqlite3.Connection,
    entity_id: str,
    period: str | None,
    renglon: str,
    record_type: str,
    search: str,
    limit: int,
    offset: int,
) -> dict[str, object]:
    """Consulta paginada de ingresos mensuales por persona con enlace al PDF."""
    active_period = period or _resolve_default_remun_period(conn, entity_id)
    if active_period is None:
        return {"period": None, "total": 0, "limit": limit, "offset": offset, "items": []}

    where_clauses = ["re.entity_id = ?", "re.period = ?"]
    params: list[object] = [entity_id, active_period]

    if renglon.strip():
        where_clauses.append("re.renglon = ?")
        params.append(normalize_text(renglon))

    if record_type.strip():
        where_clauses.append("re.record_type = ?")
        params.append(record_type.strip().lower())

    norm_search = normalize_text(search)
    if norm_search:
        like_term = f"%{norm_search}%"
        where_clauses.append(
            "(p.normalized_name LIKE ? OR re.normalized_role LIKE ? OR ou.normalized_name LIKE ?)"
        )
        params.extend([like_term, like_term, like_term])

    where_sql = " AND ".join(where_clauses)
    total_row = conn.execute(
        f"""
        SELECT COUNT(*) AS cnt
        FROM remuneration_entries re
        JOIN people p ON p.id = re.person_id
        JOIN org_units ou ON ou.id = re.org_unit_id
        WHERE {where_sql}
        """,
        params,
    ).fetchone()
    total = int(total_row["cnt"]) if total_row else 0

    rows = conn.execute(
        f"""
        SELECT
            re.id,
            re.person_id,
            p.normalized_name,
            re.raw_name,
            re.raw_role,
            re.raw_org_unit,
            re.renglon,
            re.record_type,
            re.sessions_count,
            re.dietas_gtq,
            re.base_salary_gtq,
            re.bonuses_gtq,
            re.representation_gtq,
            re.total_income_gtq,
            re.total_deductions_gtq,
            re.net_pay_gtq,
            re.viaticos_gtq,
            re.page_number,
            d.title_web,
            d.source_url,
            (
                SELECT GROUP_CONCAT(af.summary, ' | ')
                FROM audit_findings af
                WHERE af.entry_id = re.id
            ) AS anomaly_summary
        FROM remuneration_entries re
        JOIN people p ON p.id = re.person_id
        JOIN org_units ou ON ou.id = re.org_unit_id
        JOIN documents d ON d.id = re.document_id
        WHERE {where_sql}
        ORDER BY re.total_income_gtq DESC, p.normalized_name ASC
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    items: list[dict[str, object]] = []
    for row in rows:
        item = dict(row)
        item["renglon_label"] = get_renglon_label(str(row["renglon"]))
        items.append(item)

    return {
        "period": active_period,
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": items,
    }


def query_person_profile(
    conn: sqlite3.Connection,
    entity_id: str,
    person_id: int,
) -> dict[str, object]:
    """Devuelve la ficha cruzada de una persona (Directorio 03 + Remuneraciones 04)."""
    person_row = conn.execute(
        """
        SELECT id, normalized_name, raw_name_latest, first_seen_period, last_seen_period
        FROM people
        WHERE entity_id = ? AND id = ?
        """,
        (entity_id, person_id),
    ).fetchone()
    if person_row is None:
        return {"error": f"Persona no encontrada: {person_id}"}

    dir_rows = conn.execute(
        """
        SELECT
            de.period, de.raw_role, de.raw_org_unit, de.email, de.phone,
            de.page_number, d.source_url, d.title_web
        FROM directory_entries de
        JOIN documents d ON d.id = de.document_id
        WHERE de.entity_id = ? AND de.person_id = ?
        ORDER BY de.period DESC, de.id DESC
        """,
        (entity_id, person_id),
    ).fetchall()

    rem_rows = conn.execute(
        """
        SELECT
            re.period, re.record_type, re.renglon, re.raw_role, re.raw_org_unit,
            re.base_salary_gtq, re.dietas_gtq, re.bonuses_gtq,
            re.total_income_gtq, re.net_pay_gtq, re.page_number,
            d.source_url, d.title_web
        FROM remuneration_entries re
        JOIN documents d ON d.id = re.document_id
        WHERE re.entity_id = ? AND re.person_id = ?
        ORDER BY re.period DESC, re.record_type ASC, re.id DESC
        """,
        (entity_id, person_id),
    ).fetchall()

    rem_items: list[dict[str, object]] = []
    total_income_sum = 0.0
    total_net_sum = 0.0
    for row in rem_rows:
        item = dict(row)
        item["renglon_label"] = get_renglon_label(str(row["renglon"]))
        total_income_sum += float(row["total_income_gtq"])
        total_net_sum += float(row["net_pay_gtq"])
        rem_items.append(item)

    return {
        "person": dict(person_row),
        "totals": {
            "directory_periods": len(dir_rows),
            "remuneration_records": len(rem_items),
            "total_income_gtq": round(total_income_sum, 2),
            "total_net_pay_gtq": round(total_net_sum, 2),
        },
        "directory_history": [dict(r) for r in dir_rows],
        "remuneration_history": rem_items,
    }
