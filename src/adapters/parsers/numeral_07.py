"""Parser determinístico para Numeral 07 — Presupuesto inicial (SICOIN GL)."""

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
    count_amounts,
    detect_sicoin_header,
    extract_pdf_pages,
    is_formulation_header_line,
    is_formulation_income_leaf,
    parse_amounts_tail,
    record_budget_finding,
)
from src.adapters.parsers.sicoin_modifications import (
    detect_modification_header,
    persist_modification_document,
)
from src.adapters.persistence.db import init_db
from src.domain.normalize import clean_whitespace, parse_gtq_amount
from src.domain.settings import DB_PATH

TOLERANCE_GTQ = 1.0
_INCOME_ENTRY_RE = re.compile(
    r"^\s*(\d{2}\.\d{2}\.\d{2}\.\d{2}\.\d{2})(?:\.(\d{2})\s+(\d{4})\s+(\d{4}))?\s+(.+)$"
)
_LEAF_EXPENSE_RE = re.compile(r"^\s*(\d{3})\s+(\d{2}-\d{4}-\d{4})\s+(.+)$")
_HIER_LINE_RE = re.compile(r"^(\s*)(\d{2,3})\s+(.+)$")
_TOTALES_RE = re.compile(
    r"TOTALES?:\s*([\d,]+\.\d{2})\s+([\d,]+\.\d{2})(?:\s+([\d,]+\.\d{2}))?",
    re.I,
)


@dataclass(frozen=True)
class ParsedBudgetRow:
    """Fila de formulación presupuestaria lista para insertar en `budget_entries`."""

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
    anteproyecto_gtq: float
    asignado_gtq: float


def _strip_trailing_amounts(text: str) -> str:
    cleaned = re.sub(r"(?:\s+-?\d{1,3}(?:,\d{3})*\.\d{2})+\s*$", "", text)
    return clean_whitespace(cleaned)


def _extract_reported_asignado_total(pages: list[str]) -> float | None:
    for page_text in reversed(pages):
        for line in reversed(page_text.splitlines()):
            match = _TOTALES_RE.search(line)
            if match:
                val = match.group(3) or match.group(2)
                return parse_gtq_amount(val)
    return None


def parse_formulation_income(pages: list[str]) -> tuple[list[ParsedBudgetRow], float | None]:
    """Extrae partidas hoja de Formulación Presupuestaria de Ingresos."""
    raw_entries: list[tuple[int, str, str, str]] = []
    cur: tuple[int, str, str, str] | None = None

    def flush_current() -> None:
        nonlocal cur
        if cur is not None:
            raw_entries.append(cur)
            cur = None

    for page_idx, page_text in enumerate(pages, start=1):
        for line in page_text.splitlines():
            if is_formulation_header_line(line):
                flush_current()
                continue
            match = _INCOME_ENTRY_RE.match(line)
            if match:
                flush_current()
                src = (
                    f"{match.group(2)}-{match.group(3)}-{match.group(4)}" if match.group(2) else ""
                )
                code = f"{match.group(1)}.{match.group(2)}" if match.group(2) else match.group(1)
                cur = (page_idx, code, src, match.group(5))
            elif cur is not None:
                cur = (cur[0], cur[1], cur[2], f"{cur[3]} {line.strip()}")
                if count_amounts(cur[3]) >= 2:
                    flush_current()
    flush_current()

    parsed_rows: list[tuple[int, str, str, str, float, float]] = []
    for page_idx, code, source, rest in raw_entries:
        parsed = parse_amounts_tail(rest, 2)
        if parsed is None:
            continue
        desc, vals = parsed
        parsed_rows.append((page_idx, code, source, desc, vals[0], vals[1]))

    code_pairs = [(r[1], r[2]) for r in parsed_rows]
    rows: list[ParsedBudgetRow] = []
    for idx, (page_idx, code, source, desc, ante_val, asig_val) in enumerate(parsed_rows):
        if not is_formulation_income_leaf(idx, code_pairs):
            continue
        rows.append(
            ParsedBudgetRow(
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
                anteproyecto_gtq=ante_val,
                asignado_gtq=asig_val,
            )
        )
    return (rows, _extract_reported_asignado_total(pages))


def parse_formulation_expense(pages: list[str]) -> tuple[list[ParsedBudgetRow], float | None]:
    """Extrae partidas hoja de Formulación Presupuestaria de Egresos."""
    prog_code = prog_name = subp_code = ""
    proj_code = proj_name = act_code = act_name = work_code = work_name = ""
    rows: list[ParsedBudgetRow] = []
    cur: list[str] | None = None
    cur_page = 1

    def flush_leaf() -> None:
        nonlocal cur
        if cur is None:
            return
        renglon, source, rest = cur
        cur = None
        parsed = parse_amounts_tail(rest, 3) or parse_amounts_tail(rest, 2)
        if parsed is None:
            return
        desc, vals = parsed
        exp_group, sp_class = classify_spending(proj_code, work_code, renglon)
        rows.append(
            ParsedBudgetRow(
                page_number=cur_page,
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
                anteproyecto_gtq=vals[0],
                asignado_gtq=vals[-1],
            )
        )

    for page_idx, page_text in enumerate(pages, start=1):
        for line in page_text.splitlines():
            if is_formulation_header_line(line):
                flush_leaf()
                continue

            leaf_match = _LEAF_EXPENSE_RE.match(line)
            if leaf_match:
                flush_leaf()
                cur_page = page_idx
                cur = [leaf_match.group(1), leaf_match.group(2), leaf_match.group(3)]
                if count_amounts(cur[2]) >= 3:
                    flush_leaf()
                continue

            hier_match = _HIER_LINE_RE.match(line)
            if hier_match:
                flush_leaf()
                indent = len(hier_match.group(1))
                code = hier_match.group(2)
                label = _strip_trailing_amounts(hier_match.group(3))
                if not label:
                    continue
                if indent == 0 and len(code) == 2:
                    prog_code, prog_name = code, label
                    subp_code = proj_code = proj_name = ""
                    act_code = act_name = work_code = work_name = ""
                elif indent <= 2 and len(code) == 3:
                    subp_code = code
                    proj_code = proj_name = act_code = act_name = work_code = work_name = ""
                elif 3 <= indent <= 5 and len(code) == 3:
                    proj_code, proj_name = code, label
                    act_code = act_name = work_code = work_name = ""
                elif 6 <= indent <= 8 and len(code) == 3:
                    act_code, act_name = code, label
                    work_code = work_name = ""
                elif 9 <= indent <= 12 and len(code) == 3:
                    work_code, work_name = code, label
                continue

            if cur is not None:
                cur[2] = f"{cur[2]} {line.strip()}"
                if count_amounts(cur[2]) >= 3:
                    flush_leaf()

    flush_leaf()
    return (rows, _extract_reported_asignado_total(pages))


def persist_formulation_document(
    conn: sqlite3.Connection,
    entity_id: str,
    document_id: int,
    numeral: str,
    header: SicoinHeader,
    pages: list[str],
) -> int:
    """Persiste un reporte de Formulación Presupuestaria en `budget_entries`."""
    if header.flow_type == "ingresos":
        rows, reported_total = parse_formulation_income(pages)
    else:
        rows, reported_total = parse_formulation_expense(pages)

    conn.executemany(
        """
        INSERT INTO budget_entries (
            entity_id, document_id, entry_index, page_number, year, flow_type,
            account_code, program_code, program_name, subprogram_code,
            project_code, project_name, activity_code, activity_name,
            work_code, work_name, renglon, expense_group, spending_class,
            funding_source, description, anteproyecto_gtq, asignado_gtq
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                entity_id,
                document_id,
                idx,
                r.page_number,
                header.year,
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
                r.anteproyecto_gtq,
                r.asignado_gtq,
            )
            for idx, r in enumerate(rows, start=1)
        ],
    )

    parsed_sum = round(sum(r.asignado_gtq for r in rows), 2)
    if reported_total is not None and abs(parsed_sum - reported_total) > TOLERANCE_GTQ:
        record_budget_finding(
            conn=conn,
            entity_id=entity_id,
            document_id=document_id,
            numeral=numeral,
            period=header.period,
            finding_type="budget_total_mismatch",
            severity="high",
            summary=(
                f"La suma de partidas ({parsed_sum:,.2f}) no cuadra con el total oficial "
                f"({reported_total:,.2f}) en {header.flow_type} {header.year}."
            ),
            expected_value=f"Q {reported_total:,.2f}",
            reported_value=f"Q {parsed_sum:,.2f}",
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


def parse_document_07(
    conn: sqlite3.Connection,
    doc_row: sqlite3.Row,
) -> tuple[str, int]:
    """Procesa un documento del Numeral 07 (y delega si el portal publicó ejecución)."""
    from src.adapters.parsers.numeral_08 import persist_execution_document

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

    if header.report_kind == "exec":
        record_budget_finding(
            conn=conn,
            entity_id=entity_id,
            document_id=doc_id,
            numeral="07",
            period=header.period,
            finding_type="wrong_report_type",
            severity="high",
            summary=(
                f"El portal publicó un reporte de Ejecución ({header.period_inside_pdf}) "
                f"en el apartado de Numeral 07 (Presupuesto Inicial)."
            ),
            expected_value="FORMULACION PRESUPUESTARIA",
            reported_value=f"EJECUCION ({header.period_inside_pdf})",
        )
        count = persist_execution_document(conn, entity_id, doc_id, "07", header, pages)
        return ("parsed", count)

    count = persist_formulation_document(conn, entity_id, doc_id, "07", header, pages)
    return ("parsed", count)


def parse_pending_documents(
    entity_id: str | None = None,
    reparse_all: bool = False,
    db_path: Path = DB_PATH,
) -> dict[str, int]:
    """Parsea los documentos del Numeral 07 pendientes (o todos con `reparse_all=True`)."""
    conn = init_db(db_path)
    clauses = ["numeral = '07'", "local_path IS NOT NULL"]
    params: list[object] = []
    if entity_id:
        clauses.append("entity_id = ?")
        params.append(entity_id)
    if not reparse_all:
        clauses.append("parse_status != 'parsed'")

    docs = conn.execute(
        f"SELECT * FROM documents WHERE {' AND '.join(clauses)} ORDER BY year ASC, id ASC",
        params,
    ).fetchall()

    stats = {"processed": 0, "parsed": 0, "needs_ocr": 0, "error": 0, "rows": 0}
    for doc in docs:
        status, count = parse_document_07(conn, doc)
        stats["processed"] += 1
        stats[status] += 1
        stats["rows"] += count
    conn.commit()
    conn.close()
    return stats


def main() -> None:
    """Punto de entrada CLI del parser de Numeral 07."""
    parser = argparse.ArgumentParser(description="Parser determinístico Numeral 07")
    parser.add_argument("--entity", default="", help="Filtrar por ID de entidad")
    parser.add_argument("--all", action="store_true", help="Re-parsear todos los documentos")
    args = parser.parse_args()
    stats = parse_pending_documents(entity_id=args.entity or None, reparse_all=args.all)
    print(f"Parser Numeral 07 completado: {stats}")


if __name__ == "__main__":
    main()
