"""Parser determinístico para Numeral 08 — Ejecución presupuestaria (SICOIN GL)."""

from __future__ import annotations

import argparse
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from src.adapters.parsers.sicoin_common import (
    SicoinHeader,
    classify_spending,
    clear_document_budget_data,
    detect_sicoin_header,
    extract_exec_income_line,
    extract_pdf_pages,
    parse_amounts_tail,
    record_budget_finding,
)
from src.adapters.parsers.sicoin_modifications import (
    detect_modification_header,
    persist_modification_document,
)
from src.adapters.persistence.db import init_db
from src.domain.normalize import clean_whitespace
from src.domain.settings import DB_PATH

TOLERANCE_GTQ = 1.0
_LEAF_EXEC_EXP_RE = re.compile(r"^\s{0,3}(\d{3})\s+(\d{2}-\d{4}-\d{4})\s+(.+)$")
_HIER_EXEC_RE = re.compile(r"^(\s*)(\d{2,3})\s+(.+)$")
_TOTAL_EXEC_RE = re.compile(r"^\s*TOTAL\s*:\s*(.+)$", re.I)


@dataclass(frozen=True)
class ParsedExecRow:
    """Fila de ejecución presupuestaria lista para insertar en `budget_execution_entries`."""

    page_number: int
    flow_type: str
    account_code: str
    program_code: str
    program_name: str
    subprogram_code: str
    project_code: str
    project_name: str
    activity_code: str
    activity_name: str
    work_code: str
    work_name: str
    renglon: str
    expense_group: str
    spending_class: str
    funding_source: str
    description: str
    asignado_gtq: float
    modificado_gtq: float
    vigente_gtq: float
    compromiso_gtq: float
    devengado_gtq: float
    pagado_gtq: float
    saldo_disponible_gtq: float


def _strip_amounts(text: str) -> str:
    cleaned = re.sub(r"(?:\s+-?\d{1,3}(?:,\d{3})*\.\d{2})+\s*$", "", text)
    return clean_whitespace(cleaned)


def _extract_exec_totals(pages: list[str], col_count: int) -> list[float] | None:
    for page_text in reversed(pages):
        for line in reversed(page_text.splitlines()):
            match = _TOTAL_EXEC_RE.match(line)
            if not match:
                continue
            parsed = parse_amounts_tail(match.group(1), col_count)
            if parsed is not None:
                return parsed[1]
    return None


def parse_execution_income(pages: list[str]) -> tuple[list[ParsedExecRow], list[float] | None]:
    """Extrae partidas hoja de Ejecución Presupuestaria de Ingresos (`R00815432.rpt`)."""
    rows: list[ParsedExecRow] = []
    for page_idx, page_text in enumerate(pages, start=1):
        for line in page_text.splitlines():
            extracted = extract_exec_income_line(line)
            if extracted is None:
                continue
            code, source, desc, vals = extracted
            if not source:
                continue
            rows.append(
                ParsedExecRow(
                    page_number=page_idx,
                    flow_type="ingresos",
                    account_code=code,
                    program_code="",
                    program_name="",
                    subprogram_code="",
                    project_code="",
                    project_name="",
                    activity_code="",
                    activity_name="",
                    work_code="",
                    work_name="",
                    renglon="",
                    expense_group="",
                    spending_class="",
                    funding_source=source,
                    description=desc,
                    asignado_gtq=vals[0],
                    modificado_gtq=vals[2],
                    vigente_gtq=vals[3],
                    compromiso_gtq=0.0,
                    devengado_gtq=vals[4],
                    pagado_gtq=vals[4],
                    saldo_disponible_gtq=vals[6],
                )
            )
    return (rows, _extract_exec_totals(pages, 7))


def parse_execution_expense(pages: list[str]) -> tuple[list[ParsedExecRow], list[float] | None]:
    """Extrae partidas hoja de Ejecución de Egresos del Ejercicio (`R00814981.rpt`)."""
    prog_code = prog_name = subp_code = ""
    proj_code = proj_name = act_code = act_name = work_code = work_name = ""
    rows: list[ParsedExecRow] = []
    skip_tokens = (
        "SIAF:",
        "MUNICIPALIDAD DE",
        "DEPARTAMENTO DE",
        "CLASIFICAC",
        "USUARIO:",
        "EJECUCIÓN DE EGRESOS",
        "EJECUCION DE EGRESOS",
        "PERIODO DEL:",
        "TODOS LOS PROGRAMAS",
        "EN EL EJERCICIO",
        "PROG SUBP",
        "RENGLON",
        "ASIGNADO",
        "COMPROMISO",
        "TOTAL :",
        "TOTAL:",
    )

    for page_idx, page_text in enumerate(pages, start=1):
        for line in page_text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            upper = stripped.upper()
            if any(tok in upper for tok in skip_tokens):
                continue

            leaf_match = _LEAF_EXEC_EXP_RE.match(line)
            if leaf_match:
                renglon = leaf_match.group(1)
                source = leaf_match.group(2)
                parsed = parse_amounts_tail(leaf_match.group(3), 11)
                if parsed is None:
                    continue
                desc, vals = parsed
                # vals: [Asignado, Modificado, Vigente, PreComp, Comp, Devengado, Pagado,
                #        ExtraPresup, SaldoDisp, SaldoDev, SaldoPag]
                exp_group, sp_class = classify_spending(proj_code, work_code, renglon)
                rows.append(
                    ParsedExecRow(
                        page_number=page_idx,
                        flow_type="egresos",
                        account_code="",
                        program_code=prog_code,
                        program_name=prog_name,
                        subprogram_code=subp_code,
                        project_code=proj_code,
                        project_name=proj_name,
                        activity_code=act_code,
                        activity_name=act_name,
                        work_code=work_code,
                        work_name=work_name,
                        renglon=renglon,
                        expense_group=exp_group,
                        spending_class=sp_class,
                        funding_source=source,
                        description=desc,
                        asignado_gtq=vals[0],
                        modificado_gtq=vals[1],
                        vigente_gtq=vals[2],
                        compromiso_gtq=vals[4],
                        devengado_gtq=vals[5],
                        pagado_gtq=vals[6],
                        saldo_disponible_gtq=vals[8],
                    )
                )
                continue

            hier_match = _HIER_EXEC_RE.match(line)
            if not hier_match:
                continue
            indent = len(hier_match.group(1))
            code = hier_match.group(2)
            label = _strip_amounts(hier_match.group(3))
            if not label:
                continue
            if 1 <= indent <= 3 and len(code) == 2:
                prog_code, prog_name = code, label
                subp_code = proj_code = proj_name = act_code = act_name = work_code = work_name = ""
            elif 4 <= indent <= 8 and len(code) in {2, 3}:
                subp_code = code.zfill(3)
                proj_code = proj_name = act_code = act_name = work_code = work_name = ""
            elif 9 <= indent <= 10 and len(code) == 3:
                proj_code, proj_name = code, label
                act_code = act_name = work_code = work_name = ""
            elif 11 <= indent <= 12 and len(code) == 3:
                act_code, act_name = code, label
                work_code = work_name = ""
            elif 13 <= indent <= 15 and len(code) == 3:
                work_code, work_name = code, label

    return (rows, _extract_exec_totals(pages, 11))


def persist_execution_document(
    conn: sqlite3.Connection,
    entity_id: str,
    document_id: int,
    numeral: str,
    header: SicoinHeader,
    pages: list[str],
) -> int:
    """Persiste un reporte de Ejecución Presupuestaria en `budget_execution_entries`."""
    if header.flow_type == "ingresos":
        rows, reported = parse_execution_income(pages)
    else:
        rows, reported = parse_execution_expense(pages)

    conn.executemany(
        """
        INSERT INTO budget_execution_entries (
            entity_id, document_id, entry_index, page_number, year, month, period,
            flow_type, account_code, program_code, program_name, subprogram_code,
            project_code, project_name, activity_code, activity_name,
            work_code, work_name, renglon, expense_group, spending_class,
            funding_source, description, asignado_gtq, modificado_gtq, vigente_gtq,
            compromiso_gtq, devengado_gtq, pagado_gtq, saldo_disponible_gtq
        )
        VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
        )
        """,
        [
            (
                entity_id,
                document_id,
                idx,
                r.page_number,
                header.year,
                header.month,
                header.period,
                r.flow_type,
                r.account_code,
                r.program_code,
                r.program_name,
                r.subprogram_code,
                r.project_code,
                r.project_name,
                r.activity_code,
                r.activity_name,
                r.work_code,
                r.work_name,
                r.renglon,
                r.expense_group,
                r.spending_class,
                r.funding_source,
                r.description,
                r.asignado_gtq,
                r.modificado_gtq,
                r.vigente_gtq,
                r.compromiso_gtq,
                r.devengado_gtq,
                r.pagado_gtq,
                r.saldo_disponible_gtq,
            )
            for idx, r in enumerate(rows, start=1)
        ],
    )

    if reported is not None:
        if header.flow_type == "ingresos":
            exp_vig, exp_dev = reported[3], reported[4]
        else:
            exp_vig, exp_dev = reported[2], reported[5]
        sum_vig = round(sum(r.vigente_gtq for r in rows), 2)
        sum_dev = round(sum(r.devengado_gtq for r in rows), 2)
        if abs(sum_vig - exp_vig) > TOLERANCE_GTQ or abs(sum_dev - exp_dev) > TOLERANCE_GTQ:
            record_budget_finding(
                conn=conn,
                entity_id=entity_id,
                document_id=document_id,
                numeral=numeral,
                period=header.period,
                finding_type="budget_total_mismatch",
                severity="high",
                summary=(
                    f"Descuadre en {header.flow_type} {header.period}: Vigente extraído "
                    f"{sum_vig:,.2f} vs {exp_vig:,.2f}; Devengado {sum_dev:,.2f} vs {exp_dev:,.2f}."
                ),
                expected_value=f"Vigente Q {exp_vig:,.2f} / Devengado Q {exp_dev:,.2f}",
                reported_value=f"Vigente Q {sum_vig:,.2f} / Devengado Q {sum_dev:,.2f}",
            )

    conn.execute(
        """
        UPDATE documents
        SET period_inside_pdf = ?, extraction_method = 'pdftotext-layout',
            parse_status = 'parsed', row_count = ?, notes = NULL
        WHERE id = ?
        """,
        (header.period_inside_pdf, len(rows), document_id),
    )
    return len(rows)


def parse_document_08(
    conn: sqlite3.Connection,
    doc_row: sqlite3.Row,
) -> tuple[str, int]:
    """Procesa un documento del Numeral 08 (y delega si el portal publicó formulación)."""
    from src.adapters.parsers.numeral_07 import persist_formulation_document

    doc_id = int(doc_row["id"])
    entity_id = str(doc_row["entity_id"])
    local_path = Path(str(doc_row["local_path"]))
    fallback_year = int(doc_row["year"])

    clear_document_budget_data(conn, doc_id)
    pages = extract_pdf_pages(local_path)
    if not pages or not "".join(pages).strip():
        conn.execute(
            "UPDATE documents SET parse_status = 'needs_ocr', "
            "notes = 'Sin texto extraíble' WHERE id = ?",
            (doc_id,),
        )
        return ("needs_ocr", 0)

    header = detect_sicoin_header(pages[0], fallback_year=fallback_year)
    if header is None:
        mod_header = detect_modification_header(pages[0], fallback_year=fallback_year)
        if mod_header is not None:
            return persist_modification_document(conn, doc_id, entity_id, pages, mod_header)
        conn.execute(
            "UPDATE documents SET parse_status = 'error', "
            "notes = 'Encabezado SICOIN no reconocido' WHERE id = ?",
            (doc_id,),
        )
        return ("error", 0)

    if header.report_kind == "form":
        record_budget_finding(
            conn=conn,
            entity_id=entity_id,
            document_id=doc_id,
            numeral="08",
            period=header.period,
            finding_type="wrong_report_type",
            severity="high",
            summary=(
                f"El portal publicó un reporte de Formulación ({header.period_inside_pdf}) "
                f"en lugar de Ejecución ({doc_row['title_web']})."
            ),
            expected_value=f"EJECUCION ({doc_row['title_web']})",
            reported_value=f"FORMULACION ({header.period_inside_pdf})",
        )
        count = persist_formulation_document(conn, entity_id, doc_id, "08", header, pages)
        return ("parsed", count)

    count = persist_execution_document(conn, entity_id, doc_id, "08", header, pages)
    return ("parsed", count)


def parse_pending_documents(
    entity_id: str | None = None,
    reparse_all: bool = False,
    db_path: Path = DB_PATH,
) -> dict[str, int]:
    """Parsea los documentos del Numeral 08 pendientes (o todos con `reparse_all=True`)."""
    conn = init_db(db_path)
    clauses = ["numeral = '08'", "local_path IS NOT NULL"]
    params: list[object] = []
    if entity_id:
        clauses.append("entity_id = ?")
        params.append(entity_id)
    if not reparse_all:
        clauses.append("parse_status != 'parsed'")

    docs = conn.execute(
        f"SELECT * FROM documents WHERE {' AND '.join(clauses)} "
        "ORDER BY year ASC, month ASC, id ASC",
        params,
    ).fetchall()

    stats = {"processed": 0, "parsed": 0, "needs_ocr": 0, "error": 0, "rows": 0}
    for doc in docs:
        status, count = parse_document_08(conn, doc)
        stats["processed"] += 1
        stats[status] += 1
        stats["rows"] += count
    conn.commit()
    conn.close()
    return stats


def main() -> None:
    """Punto de entrada CLI del parser de Numeral 08."""
    parser = argparse.ArgumentParser(description="Parser determinístico Numeral 08")
    parser.add_argument("--entity", default="", help="Filtrar por ID de entidad")
    parser.add_argument("--all", action="store_true", help="Re-parsear todos los documentos")
    args = parser.parse_args()
    stats = parse_pending_documents(entity_id=args.entity or None, reparse_all=args.all)
    print(f"Parser Numeral 08 completado: {stats}")


if __name__ == "__main__":
    main()
