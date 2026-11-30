"""Utilidades compartidas para parsing determinístico de reportes SIAF SICOIN GL."""

from __future__ import annotations

import re
import sqlite3
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from src.domain.normalize import clean_whitespace, normalize_text, parse_gtq_amount

_EXERCISE_RE = re.compile(r"EJERCICIO:\s*(\d{4})")
_DATE_RANGE_RE = re.compile(
    r"(?:PERIODO DEL|FECHA DE):\s*(\d{2})/(\d{2})/(\d{4})\s+AL:\s*(\d{2})/(\d{2})/(\d{4})"
)
_INCOME_CODE_RE = re.compile(
    r"^\s*(\d{2}\.\d{2}\.\d{2}\.\d{2}\.\d{2})(?:\.(\d{2})\s+(\d{4})\s+(\d{4}))?\s+(.+)$"
)
_EXEC_INCOME_CODE_RE = re.compile(
    r"^\s*(\d{2}\.\d{2}\.\d{2}\.\d{2}\.\d{2})\.?\s+(.+?)\s+(\d{2}-\d{4}-\d{4})\s+(.+)$"
)
_EXEC_INCOME_PARENT_RE = re.compile(r"^\s*(\d{2}\.\d{2}\.\d{2}\.\d{2}\.\d{2})\.?\s+(.+)$")
_AMOUNT_RE = re.compile(r"-?\d{1,3}(?:,\d{3})*\.\d{2}")
_FORM_HEADER_RE = re.compile(
    r"^\s*(?:"
    r"SIAF:\s*SICOIN"
    r"|MUNICIPALIDAD DE [A-ZÁÉÍÓÚÑ\s]+$"
    r"|DEPARTAMENTO DE [A-ZÁÉÍÓÚÑ\s]+$"
    r"|CLASIFICACI[ÓO]N INSTITUCIONAL:"
    r"|REPORTE:\s*R\d+"
    r"|USUARIO:\s*\S+"
    r"|FORMULACION PRESUPUESTARIA"
    r"|PROYECTO DE PRESUPUESTO"
    r"|EJERCICIO:\s*\d{4}"
    r"|ESTRUCTURA\s+NOMBRE ESTRUCTURA"
    r"|TOTALES?:"
    r")",
    re.I,
)


@dataclass(frozen=True)
class SicoinHeader:
    """Metadatos detectados en la primera página de un reporte SICOIN GL."""

    report_kind: str  # "form" | "exec"
    flow_type: str  # "ingresos" | "egresos"
    year: int
    month: int | None
    period: str | None
    period_inside_pdf: str


def extract_pdf_pages(pdf_path: Path) -> list[str]:
    """Extrae texto con layout preservado página por página usando `pdftotext`."""
    if pdf_path.suffix.lower() != ".pdf" or not pdf_path.exists():
        return []
    try:
        proc = subprocess.run(
            ["pdftotext", "-layout", str(pdf_path), "-"],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError:
        return []
    pages = proc.stdout.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    return pages


def detect_sicoin_header(first_page: str, fallback_year: int) -> SicoinHeader | None:
    """Identifica el tipo de reporte SICOIN GL y su período real."""
    norm = normalize_text(first_page)
    report_kind = ""
    flow_type = ""
    if "FORMULACION PRESUPUESTARIA DE INGRESOS" in norm:
        report_kind, flow_type = "form", "ingresos"
    elif "FORMULACION PRESUPUESTARIA DE EGRESOS" in norm:
        report_kind, flow_type = "form", "egresos"
    elif "EJECUCION PRESUPUESTARIA DE INGRESOS" in norm:
        report_kind, flow_type = "exec", "ingresos"
    elif "EJECUCION DE EGRESOS DEL EJERCICIO" in norm:
        report_kind, flow_type = "exec", "egresos"
    else:
        return None

    date_match = _DATE_RANGE_RE.search(norm)
    if date_match:
        yr = int(date_match.group(3))
        mo = int(date_match.group(2))
        period = f"{yr:04d}-{mo:02d}"
        inside = (
            f"{date_match.group(1)}/{date_match.group(2)}/{yr} - "
            f"{date_match.group(4)}/{date_match.group(5)}/{date_match.group(6)}"
        )
        return SicoinHeader(
            report_kind=report_kind,
            flow_type=flow_type,
            year=yr,
            month=mo,
            period=period,
            period_inside_pdf=inside,
        )

    ex_match = _EXERCISE_RE.search(norm)
    yr = int(ex_match.group(1)) if ex_match else fallback_year
    return SicoinHeader(
        report_kind=report_kind,
        flow_type=flow_type,
        year=yr,
        month=None,
        period=f"{yr:04d}",
        period_inside_pdf=f"EJERCICIO {yr:04d}",
    )


def classify_spending(project_code: str, work_code: str, renglon: str) -> tuple[str, str]:
    """Clasifica una partida de egresos en grupo de gasto y funcionamiento vs. inversión."""
    expense_group = renglon[0] if renglon and renglon[0].isdigit() else ""
    is_investment = (
        project_code not in {"", "000"} or work_code not in {"", "000"} or expense_group == "3"
    )
    return (expense_group, "inversion" if is_investment else "funcionamiento")


def is_formulation_header_line(line: str) -> bool:
    """Devuelve True si la línea es encabezado o pie de página de Formulación SICOIN."""
    stripped = line.strip()
    if not stripped:
        return True
    if _FORM_HEADER_RE.match(stripped):
        return True
    return (
        "PAGINA:" in stripped.upper()
        and "REPORTE:" not in stripped.upper()
        and ("SIAF:" in stripped.upper() or "PÁGINA" in stripped.upper())
    )


def _trimmed_code_parts(account_code: str) -> list[str]:
    parts = [p for p in account_code.strip(".").split(".")[:5] if p]
    while parts and parts[-1] == "00":
        parts.pop()
    return parts


def is_formulation_income_leaf(
    idx: int,
    entries: list[tuple[str, str]],
) -> bool:
    """Devuelve True si la cuenta de Formulación de Ingresos no tiene descendientes."""
    code1, src1 = entries[idx]
    p1 = _trimmed_code_parts(code1)
    if not p1:
        return False
    t1 = tuple(p1) + ((src1,) if src1 else ())
    for j, (code2, src2) in enumerate(entries):
        if j == idx:
            continue
        p2 = _trimmed_code_parts(code2)
        if not p2:
            continue
        if (
            len(p1) == 3
            and p1[2].endswith("0")
            and len(p2) >= 3
            and p2[:2] == p1[:2]
            and p2[2] != p1[2]
            and p2[2][0] == p1[2][0]
        ):
            return False
        t2 = tuple(p2) + ((src2,) if src2 else ())
        if len(t2) > len(t1) and t2[: len(t1)] == t1:
            return False
    return True


def parse_amounts_tail(text: str, expected_count: int) -> tuple[str, list[float]] | None:
    """Extrae los últimos `expected_count` montos decimales de una línea y su texto previo."""
    matches = list(_AMOUNT_RE.finditer(text))
    if len(matches) < expected_count:
        return None
    tail = matches[-expected_count:]
    desc = clean_whitespace(_AMOUNT_RE.sub(" ", text[: tail[0].start()]))
    vals = [parse_gtq_amount(m.group(0)) for m in tail]
    return (desc, vals)


def extract_form_income_line(line: str) -> tuple[str, str, str, list[float]] | None:
    """Extrae una línea de Formulación de Ingresos: (cuenta, fuente, desc, [col1, col2])."""
    match = _INCOME_CODE_RE.match(line)
    if not match:
        return None
    base_code = match.group(1)
    src_tail = ""
    if match.group(2) and match.group(3) and match.group(4):
        src_tail = f"{match.group(2)}-{match.group(3)}-{match.group(4)}"
    rest = match.group(5)
    parsed = parse_amounts_tail(rest, 2)
    if parsed is None:
        return None
    desc, vals = parsed
    full_code = f"{base_code}.{match.group(2)}" if match.group(2) else base_code
    return (full_code, src_tail, desc, vals)


def extract_exec_income_line(line: str) -> tuple[str, str, str, list[float]] | None:
    """Extrae una línea de Ejecución de Ingresos: (cuenta, fuente, desc, [7 montos])."""
    match = _EXEC_INCOME_CODE_RE.match(line)
    if match:
        code, rest, source, tail_str = (
            match.group(1),
            clean_whitespace(match.group(2)),
            match.group(3),
            match.group(4),
        )
        parsed = parse_amounts_tail(tail_str, 7)
        if parsed is None:
            return None
        extra_desc, vals = parsed
        desc = clean_whitespace(f"{rest} {extra_desc}")
        return (code, source, desc, vals)

    parent_match = _EXEC_INCOME_PARENT_RE.match(line)
    if not parent_match:
        return None
    parsed = parse_amounts_tail(parent_match.group(2), 7)
    if parsed is None:
        return None
    desc, vals = parsed
    return (parent_match.group(1), "", desc, vals)


def record_budget_finding(
    conn: sqlite3.Connection,
    entity_id: str,
    document_id: int,
    numeral: str,
    period: str | None,
    finding_type: str,
    severity: str,
    summary: str,
    expected_value: str,
    reported_value: str,
) -> None:
    """Registra un hallazgo de auditoría presupuestaria en `audit_findings`."""
    conn.execute(
        """
        INSERT INTO audit_findings (
            entity_id, document_id, entry_id, numeral, period, page_number,
            row_number, person_id, finding_type, severity, summary,
            expected_value, reported_value, created_at, verification_status
        )
        VALUES (?, ?, NULL, ?, ?, 1, NULL, NULL, ?, ?, ?, ?, ?, ?, 'verified_official_error')
        """,
        (
            entity_id,
            document_id,
            numeral,
            period,
            finding_type,
            severity,
            summary,
            expected_value,
            reported_value,
            datetime.now(UTC).isoformat(),
        ),
    )


def clear_document_budget_data(conn: sqlite3.Connection, document_id: int) -> None:
    """Elimina registros previos de presupuesto/ejecución y hallazgos de un documento."""
    conn.execute("DELETE FROM budget_entries WHERE document_id = ?", (document_id,))
    conn.execute("DELETE FROM budget_execution_entries WHERE document_id = ?", (document_id,))
    conn.execute("DELETE FROM budget_modification_entries WHERE document_id = ?", (document_id,))
    conn.execute(
        """
        DELETE FROM audit_findings
        WHERE document_id = ? AND finding_type IN ('budget_total_mismatch', 'wrong_report_type')
        """,
        (document_id,),
    )


def count_amounts(text: str) -> int:
    """Cuenta cuántos montos decimales aparecen en `text`."""
    return len(_AMOUNT_RE.findall(text))
