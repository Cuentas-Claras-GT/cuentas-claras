"""Consultas SQL para el registro de incoherencias (`audit_findings`)."""

from __future__ import annotations

import sqlite3

FINDING_TYPE_LABELS: dict[str, str] = {
    "period_mismatch": "Discrepancia de período (web vs. PDF)",
    "net_exceeds_income": "Líquido mayor que Total Ingreso",
    "arithmetic_income_mismatch": "Descuadre en suma de Total Ingreso",
    "arithmetic_net_mismatch": "Descuadre en cálculo de Líquido",
    "budget_total_mismatch": "Descuadre contra Total oficial SICOIN GL",
    "wrong_report_type": "Reporte publicado en numeral/período equivocado",
}


def query_audit_findings(
    conn: sqlite3.Connection,
    entity_id: str,
    finding_type: str,
    numeral: str,
    period: str,
    limit: int,
    offset: int,
) -> dict[str, object]:
    """Devuelve resumen por tipo y listado paginado de incoherencias."""
    type_rows = conn.execute(
        """
        SELECT finding_type, severity, COUNT(*) AS cnt
        FROM audit_findings
        WHERE entity_id = ?
        GROUP BY finding_type, severity
        ORDER BY cnt DESC
        """,
        (entity_id,),
    ).fetchall()

    by_type = [
        {
            "finding_type": str(r["finding_type"]),
            "label": FINDING_TYPE_LABELS.get(str(r["finding_type"]), str(r["finding_type"])),
            "severity": str(r["severity"]),
            "count": int(r["cnt"]),
        }
        for r in type_rows
    ]

    where_clauses = ["af.entity_id = ?"]
    params: list[object] = [entity_id]

    if finding_type.strip():
        where_clauses.append("af.finding_type = ?")
        params.append(finding_type.strip())
    if numeral.strip():
        where_clauses.append("af.numeral = ?")
        params.append(numeral.strip())
    if period.strip():
        where_clauses.append("af.period = ?")
        params.append(period.strip())

    where_sql = " AND ".join(where_clauses)
    total_row = conn.execute(
        f"SELECT COUNT(*) AS cnt FROM audit_findings af WHERE {where_sql}",
        params,
    ).fetchone()
    total = int(total_row["cnt"]) if total_row else 0

    rows = conn.execute(
        f"""
        SELECT
            af.id,
            af.numeral,
            af.period,
            af.page_number,
            af.row_number,
            af.person_id,
            p.normalized_name AS person_name,
            af.finding_type,
            af.severity,
            af.summary,
            af.expected_value,
            af.reported_value,
            af.verification_status,
            af.verification_score,
            d.title_web,
            d.source_url
        FROM audit_findings af
        JOIN documents d ON d.id = af.document_id
        LEFT JOIN people p ON p.id = af.person_id
        WHERE {where_sql}
        ORDER BY
            CASE af.severity WHEN 'high' THEN 0 ELSE 1 END ASC,
            af.period DESC,
            af.id ASC
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    items: list[dict[str, object]] = []
    for row in rows:
        item = dict(row)
        item["finding_label"] = FINDING_TYPE_LABELS.get(
            str(row["finding_type"]), str(row["finding_type"])
        )
        items.append(item)

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "by_type": by_type,
        "items": items,
    }
