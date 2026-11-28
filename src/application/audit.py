"""Motor determinístico de detección y registro de incoherencias."""

from __future__ import annotations

import argparse
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from src.adapters.persistence.db import init_db
from src.adapters.persistence.queries.core import detect_discrepancy
from src.domain.settings import DB_PATH

TOLERANCE_GTQ = 1.0


@dataclass(frozen=True)
class AuditFinding:
    """Hallazgo objetivo registrado durante la auditoría automática."""

    entity_id: str
    document_id: int
    entry_id: int | None
    numeral: str
    period: str | None
    page_number: int | None
    row_number: int | None
    person_id: int | None
    finding_type: str
    severity: str
    summary: str
    expected_value: str
    reported_value: str


def _collect_document_findings(conn: sqlite3.Connection, entity_id: str) -> list[AuditFinding]:
    docs = conn.execute(
        """
        SELECT id, numeral, year, month, title_web, period_inside_pdf
        FROM documents
        WHERE entity_id = ?
        """,
        (entity_id,),
    ).fetchall()

    findings: list[AuditFinding] = []
    for doc in docs:
        discrepancy = detect_discrepancy(
            str(doc["title_web"]),
            int(doc["year"]),
            int(doc["month"]) if doc["month"] is not None else None,
            str(doc["period_inside_pdf"]) if doc["period_inside_pdf"] else None,
        )
        if discrepancy:
            findings.append(
                AuditFinding(
                    entity_id=entity_id,
                    document_id=int(doc["id"]),
                    entry_id=None,
                    numeral=str(doc["numeral"]),
                    period=str(doc["period_inside_pdf"]) if doc["period_inside_pdf"] else None,
                    page_number=1,
                    row_number=None,
                    person_id=None,
                    finding_type="period_mismatch",
                    severity="high",
                    summary=discrepancy,
                    expected_value=str(doc["title_web"]),
                    reported_value=str(doc["period_inside_pdf"] or ""),
                )
            )
    return findings


def _collect_remuneration_findings(
    conn: sqlite3.Connection,
    entity_id: str,
) -> list[AuditFinding]:
    rows = conn.execute(
        """
        SELECT
            id, document_id, period, page_number, row_number, person_id,
            dietas_gtq, base_salary_gtq, bonuses_gtq, representation_gtq,
            total_income_gtq, total_deductions_gtq, net_pay_gtq, raw_total_income
        FROM remuneration_entries
        WHERE entity_id = ?
        """,
        (entity_id,),
    ).fetchall()

    findings: list[AuditFinding] = []
    for row in rows:
        entry_id = int(row["id"])
        doc_id = int(row["document_id"])
        period = str(row["period"]) if row["period"] else None
        page_num = int(row["page_number"])
        row_num = int(row["row_number"])
        person_id = int(row["person_id"])

        total_income = float(row["total_income_gtq"])
        deductions = float(row["total_deductions_gtq"])
        net_pay = float(row["net_pay_gtq"])
        raw_total = str(row["raw_total_income"] or "").strip()

        components_sum = round(
            float(row["base_salary_gtq"])
            + float(row["dietas_gtq"])
            + float(row["bonuses_gtq"])
            + float(row["representation_gtq"]),
            2,
        )

        net_exceeds = net_pay > total_income + TOLERANCE_GTQ
        if net_exceeds:
            findings.append(
                AuditFinding(
                    entity_id=entity_id,
                    document_id=doc_id,
                    entry_id=entry_id,
                    numeral="04",
                    period=period,
                    page_number=page_num,
                    row_number=row_num,
                    person_id=person_id,
                    finding_type="net_exceeds_income",
                    severity="high",
                    summary=(
                        f"Líquido (Q {net_pay:,.2f}) supera Total Ingreso (Q {total_income:,.2f})"
                    ),
                    expected_value=f"<= Q {total_income:,.2f}",
                    reported_value=f"Q {net_pay:,.2f}",
                )
            )

        if raw_total and abs(components_sum - total_income) > TOLERANCE_GTQ:
            findings.append(
                AuditFinding(
                    entity_id=entity_id,
                    document_id=doc_id,
                    entry_id=entry_id,
                    numeral="04",
                    period=period,
                    page_number=page_num,
                    row_number=row_num,
                    person_id=person_id,
                    finding_type="arithmetic_income_mismatch",
                    severity="medium",
                    summary=(
                        f"Suma de componentes (Q {components_sum:,.2f}) != "
                        f"Total Ingreso reportado (Q {total_income:,.2f})"
                    ),
                    expected_value=f"Q {components_sum:,.2f}",
                    reported_value=f"Q {total_income:,.2f}",
                )
            )

        expected_net = round(total_income - deductions, 2)
        if (
            not net_exceeds
            and total_income > 0.0
            and net_pay > 0.0
            and abs(expected_net - net_pay) > TOLERANCE_GTQ
        ):
            findings.append(
                AuditFinding(
                    entity_id=entity_id,
                    document_id=doc_id,
                    entry_id=entry_id,
                    numeral="04",
                    period=period,
                    page_number=page_num,
                    row_number=row_num,
                    person_id=person_id,
                    finding_type="arithmetic_net_mismatch",
                    severity="medium",
                    summary=(
                        f"Ingreso - Descuentos (Q {expected_net:,.2f}) != "
                        f"Líquido reportado (Q {net_pay:,.2f})"
                    ),
                    expected_value=f"Q {expected_net:,.2f}",
                    reported_value=f"Q {net_pay:,.2f}",
                )
            )

    return findings


def run_audit(entity_id: str, db_path: Path = DB_PATH) -> dict[str, int]:
    """Recalcula de forma idempotente todas las incoherencias de una entidad."""
    conn = init_db(db_path)
    now = datetime.now(UTC).isoformat()

    findings = [
        *_collect_document_findings(conn, entity_id),
        *_collect_remuneration_findings(conn, entity_id),
    ]

    conn.execute("DELETE FROM audit_findings WHERE entity_id = ?", (entity_id,))
    conn.executemany(
        """
        INSERT INTO audit_findings (
            entity_id, document_id, entry_id, numeral, period,
            page_number, row_number, person_id, finding_type,
            severity, summary, expected_value, reported_value, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                f.entity_id,
                f.document_id,
                f.entry_id,
                f.numeral,
                f.period,
                f.page_number,
                f.row_number,
                f.person_id,
                f.finding_type,
                f.severity,
                f.summary,
                f.expected_value,
                f.reported_value,
                now,
            )
            for f in findings
        ],
    )
    conn.commit()

    counts: dict[str, int] = {"total": len(findings)}
    for f in findings:
        counts[f.finding_type] = counts.get(f.finding_type, 0) + 1

    conn.close()
    return counts


def parse_args() -> argparse.Namespace:
    """Procesa argumentos CLI del motor de auditoría."""
    parser = argparse.ArgumentParser(description="Auditoría automática de incoherencias LAIP")
    parser.add_argument("--entity", default="gt-muni-quetzaltenango", help="ID de la entidad")
    return parser.parse_args()


def main() -> None:
    """Punto de entrada CLI de auditoría."""
    args = parse_args()
    counts = run_audit(entity_id=args.entity)
    print(f"Auditoría completada [{args.entity}]: {counts}")


if __name__ == "__main__":
    main()
