"""Parser determinístico para modificaciones presupuestarias SICOIN GL (R00816414 / R00816290)."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from src.adapters.parsers.sicoin_common import parse_amounts_tail
from src.domain.normalize import clean_whitespace, normalize_text

_PERIOD_RANGE_RE = re.compile(
    r"PERIODO DEL:\s*(\d{2})/(\d{2})/(\d{4})\s+AL\s+(\d{2})/(\d{2})/(\d{4})"
)
_EXPEDIENTE_RE = re.compile(r"No\.\s*Expediente:\s*(\S+)", re.IGNORECASE)
_APPROVAL_RE = re.compile(r"Fecha de aprobaci[oó]n:\s*(\d{2}/\d{2}/\d{4})", re.IGNORECASE)
_BACKING_RE = re.compile(r"Documento de respaldo:?\s*(.+?)$", re.IGNORECASE)

_EGRESO_MOD_RE = re.compile(
    r"^\s*(\d{2})\s+(\d{2})\s+(\d{3})\s+(\d{3})\s+(\d{3})\s+(\d{3})\s+(\d{2}-\d{4}-\d{4})\s+\d{2}\s+(.*)$"
)
_INGRESO_MOD_RE = re.compile(
    r"^\s*(\d{2}\.\d{2}\.\d{2}\.\d{2}\.\d{2})\.(\d{2}-\d{4}-\d{4})\s+(.*)$"
)
_STOP_LINE_RE = re.compile(
    r"^\s*(?:Totales:|Total General:|No\.\s*Expediente:|INGRESOS\b|EGRESOS\b|"
    r"MODIFICACIONES\b|SIAF:|MUNICIPALIDAD\b|DEPARTAMENTO\b|CLASIFICACI|"
    r"Ubicacion\b|Estructura Programatica\b|Fecha de aprobaci)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ModificationHeader:
    """Metadatos detectados en reportes SICOIN de modificaciones presupuestarias."""

    modification_type: str
    report_code: str
    year: int
    month: int | None
    period: str | None
    period_inside_pdf: str


@dataclass(frozen=True)
class ModificationRow:
    """Fila extraída de transferencias o ampliaciones/disminuciones presupuestarias."""

    page_number: int
    expediente_no: str
    approval_date: str
    backing_document: str
    program_code: str
    subprogram_code: str
    project_code: str
    activity_code: str
    work_code: str
    renglon: str
    funding_source: str
    description: str
    debit_gtq: float
    credit_gtq: float


def detect_modification_header(first_page: str, fallback_year: int) -> ModificationHeader | None:
    """Detecta reportes SICOIN R00816414.rpt (transferencias) y R00816290.rpt (ampliaciones)."""
    norm = normalize_text(first_page)
    if "R00816414.RPT" in norm or "DETALLE DE TRANSFERENCIAS PRESUPUESTARIAS" in norm:
        mod_type, report_code = "transferencia", "R00816414.rpt"
    elif (
        "R00816290.RPT" in norm or "DETALLE DE AMPLIACIONES Y DISMINUCIONES PRESUPUESTARIAS" in norm
    ):
        mod_type, report_code = "ampliacion_disminucion", "R00816290.rpt"
    else:
        return None

    date_match = _PERIOD_RANGE_RE.search(norm)
    if date_match:
        yr = int(date_match.group(3))
        mo = int(date_match.group(2))
        inside = (
            f"{date_match.group(1)}/{date_match.group(2)}/{yr} - "
            f"{date_match.group(4)}/{date_match.group(5)}/{date_match.group(6)}"
        )
        return ModificationHeader(
            modification_type=mod_type,
            report_code=report_code,
            year=yr,
            month=mo,
            period=f"{yr:04d}-{mo:02d}",
            period_inside_pdf=inside,
        )

    return ModificationHeader(
        modification_type=mod_type,
        report_code=report_code,
        year=fallback_year,
        month=None,
        period=f"{fallback_year:04d}",
        period_inside_pdf=f"EJERCICIO {fallback_year:04d}",
    )


def _match_row_prefix(
    line: str,
) -> tuple[str, str, str, str, str, str, str, str] | None:
    eg_match = _EGRESO_MOD_RE.match(line)
    if eg_match:
        return (
            eg_match.group(1),
            eg_match.group(2),
            eg_match.group(3),
            eg_match.group(4),
            eg_match.group(5),
            eg_match.group(6),
            eg_match.group(7),
            eg_match.group(8),
        )
    in_match = _INGRESO_MOD_RE.match(line)
    if in_match:
        return ("ING", "", "", "", "", in_match.group(1), in_match.group(2), in_match.group(3))
    return None


def parse_modification_pages(pages: list[str]) -> list[ModificationRow]:
    """Extrae filas de modificaciones presupuestarias a partir de páginas de `pdftotext`."""
    rows: list[ModificationRow] = []
    expediente_no = ""
    approval_date = ""
    backing_document = ""

    for page_idx, page_text in enumerate(pages, start=1):
        lines = page_text.splitlines()
        idx = 0
        while idx < len(lines):
            line = lines[idx]

            exp_m = _EXPEDIENTE_RE.search(line)
            if exp_m and exp_m.group(1).lower() != "fecha":
                expediente_no = clean_whitespace(exp_m.group(1))
                approval_date = ""
                backing_document = ""

            app_m = _APPROVAL_RE.search(line)
            if app_m:
                approval_date = app_m.group(1)

            back_m = _BACKING_RE.search(line)
            if back_m:
                raw_back = clean_whitespace(back_m.group(1))
                if raw_back and not raw_back.lower().startswith("totales"):
                    backing_document = raw_back

            matched = _match_row_prefix(line)
            if matched is None:
                idx += 1
                continue

            prog, subp, proj, act, work, renglon, source, tail = matched
            parsed = parse_amounts_tail(tail, 2)
            consumed = 1

            if parsed is None and idx + 1 < len(lines):
                nxt = lines[idx + 1]
                if not _STOP_LINE_RE.match(nxt) and _match_row_prefix(nxt) is None:
                    nxt_parsed = parse_amounts_tail(nxt, 2)
                    if nxt_parsed is not None:
                        extra_desc, vals = nxt_parsed
                        parsed = (clean_whitespace(f"{tail} {extra_desc}"), vals)
                        consumed = 2

            if parsed is not None:
                desc, vals = parsed
                if (
                    consumed == 1
                    and idx + 1 < len(lines)
                    and not _STOP_LINE_RE.match(lines[idx + 1])
                    and _match_row_prefix(lines[idx + 1]) is None
                    and parse_amounts_tail(lines[idx + 1], 1) is None
                ):
                    cont = clean_whitespace(lines[idx + 1])
                    if cont:
                        desc = clean_whitespace(f"{desc} {cont}")
                        consumed = 2

                rows.append(
                    ModificationRow(
                        page_number=page_idx,
                        expediente_no=expediente_no,
                        approval_date=approval_date,
                        backing_document=backing_document,
                        program_code=prog,
                        subprogram_code=subp,
                        project_code=proj,
                        activity_code=act,
                        work_code=work,
                        renglon=renglon,
                        funding_source=source,
                        description=desc,
                        debit_gtq=vals[0],
                        credit_gtq=vals[1],
                    )
                )

            idx += consumed

    return rows


def persist_modification_document(
    conn: sqlite3.Connection,
    doc_id: int,
    entity_id: str,
    pages: list[str],
    header: ModificationHeader,
) -> tuple[str, int]:
    """Guarda en SQLite las modificaciones presupuestarias y actualiza `documents`."""
    conn.execute("DELETE FROM budget_modification_entries WHERE document_id = ?", (doc_id,))
    rows = parse_modification_pages(pages)

    conn.executemany(
        """
        INSERT INTO budget_modification_entries (
            entity_id, document_id, entry_index, page_number, year, month, period,
            modification_type, expediente_no, approval_date, backing_document,
            program_code, subprogram_code, project_code, activity_code, work_code,
            renglon, funding_source, description, debit_gtq, credit_gtq
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                entity_id,
                doc_id,
                idx,
                row.page_number,
                header.year,
                header.month,
                header.period,
                header.modification_type,
                row.expediente_no,
                row.approval_date,
                row.backing_document,
                row.program_code,
                row.subprogram_code,
                row.project_code,
                row.activity_code,
                row.work_code,
                row.renglon,
                row.funding_source,
                row.description,
                row.debit_gtq,
                row.credit_gtq,
            )
            for idx, row in enumerate(rows)
        ],
    )

    notes = "" if rows else f"Sin movimientos ({header.report_code})"
    conn.execute(
        """
        UPDATE documents
        SET period_inside_pdf = ?, extraction_method = 'pdftotext_sicoin_mod',
            parse_status = 'parsed', row_count = ?, notes = ?
        WHERE id = ?
        """,
        (header.period_inside_pdf, len(rows), notes, doc_id),
    )
    return ("parsed", len(rows))
