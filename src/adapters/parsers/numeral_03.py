"""Parser determinístico para Numeral 03 — Directorio de empleados."""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from pathlib import Path

import pdfplumber

from src.adapters.persistence.db import (
    get_or_create_org_unit,
    get_or_create_person,
    init_db,
    refresh_people_periods,
)
from src.domain.normalize import (
    clean_whitespace,
    is_valid_person_name,
    normalize_person_name,
    normalize_text,
    parse_period_text,
)
from src.domain.settings import DB_PATH

_PERIOD_LINE_RE = re.compile(r"CORRESPONDE AL MES DE:\s*(.+)", re.IGNORECASE)
_UPDATED_LINE_RE = re.compile(r"FECHA DE ACTUALIZACI[OÓ]N:\s*(.+)", re.IGNORECASE)
_ALL_WHITESPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class ParsedRow:
    """Fila estructurada extraída de una tabla del Numeral 03."""

    page_number: int
    row_number: int
    raw_name: str
    raw_role: str
    raw_org_unit: str
    office_address: str
    phone: str
    extension: str
    mobile: str
    email: str


def extract_header_metadata(
    page_text: str,
    fallback_year: int,
) -> tuple[int | None, int | None, str | None, str | None]:
    """Extrae período interno y fecha de actualización del encabezado del PDF."""
    period_str: str | None = None
    parsed_year: int | None = None
    parsed_month: int | None = None
    updated_str: str | None = None

    for line in page_text.splitlines():
        period_match = _PERIOD_LINE_RE.search(line)
        if period_match:
            parsed_year, parsed_month, period_str = parse_period_text(
                period_match.group(1),
                fallback_year=fallback_year,
            )
        updated_match = _UPDATED_LINE_RE.search(line)
        if updated_match:
            updated_str = clean_whitespace(updated_match.group(1))

    return (parsed_year, parsed_month, period_str, updated_str)


def detect_column_map(row: list[str | None]) -> dict[str, int] | None:
    """Detecta dinámicamente los índices de columna a partir de la fila de encabezado."""
    norms = [normalize_text(cell) for cell in row]
    joined = " | ".join(norms)
    if "NOMBRES" not in joined or "CARGO" not in joined:
        return None

    col_map: dict[str, int] = {}
    for idx, cell in enumerate(norms):
        if cell in {"NO.", "NO", "#"} or cell.startswith("NO."):
            col_map["row_no"] = idx
        elif "NOMBRES" in cell:
            col_map["name"] = idx
        elif "CARGO" in cell:
            col_map["role"] = idx
        elif "DEPENDENCIA" in cell:
            col_map["org_unit"] = idx
        elif "DIRECCION" in cell or "SEDE" in cell:
            col_map["office_address"] = idx
        elif "TELEFONO" in cell:
            col_map["phone"] = idx
        elif "EXTENSION" in cell:
            col_map["extension"] = idx
        elif "CELULAR" in cell:
            col_map["mobile"] = idx
        elif "CORREO" in cell or "EMAIL" in cell:
            col_map["email"] = idx

    if "name" not in col_map or "role" not in col_map:
        return None
    col_map.setdefault("row_no", 0)
    return col_map


def _cell(row: list[str | None], idx: int | None) -> str:
    if idx is None or idx < 0 or idx >= len(row):
        return ""
    return clean_whitespace(row[idx])


def _clean_email(raw: str) -> str:
    return _ALL_WHITESPACE_RE.sub("", raw).lower()


def parse_pdf_directory(
    pdf_path: Path,
    fallback_year: int,
    fallback_month: int | None,
) -> tuple[str, int, int | None, str | None, str | None, list[ParsedRow]]:
    """Extrae filas del directorio desde un PDF nativo usando pdfplumber."""
    rows: list[ParsedRow] = []
    period_inside: str | None = None
    updated_inside: str | None = None
    doc_year = fallback_year
    doc_month = fallback_month
    has_any_text = False
    col_map: dict[str, int] | None = None

    with pdfplumber.open(pdf_path) as pdf:
        for page_num, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""
            if text.strip():
                has_any_text = True
            if page_num == 1 and text:
                hdr_year, hdr_month, period_inside, updated_inside = extract_header_metadata(
                    text,
                    fallback_year=fallback_year,
                )
                if hdr_year is not None:
                    doc_year = hdr_year
                if hdr_month is not None:
                    doc_month = hdr_month

            for table in page.extract_tables():
                for raw_row in table:
                    detected = detect_column_map(raw_row)
                    if detected is not None:
                        col_map = detected
                        continue

                    active_map = col_map or {
                        "row_no": 0,
                        "name": 1,
                        "role": 2,
                        "org_unit": 3,
                        "office_address": 4,
                        "phone": 5,
                        "extension": 6,
                        "mobile": 7,
                        "email": 8,
                    }

                    row_no_text = _cell(raw_row, active_map.get("row_no"))
                    if not row_no_text.isdigit():
                        continue

                    raw_name = _cell(raw_row, active_map.get("name"))
                    if not is_valid_person_name(normalize_person_name(raw_name)):
                        continue

                    rows.append(
                        ParsedRow(
                            page_number=page_num,
                            row_number=int(row_no_text),
                            raw_name=raw_name,
                            raw_role=_cell(raw_row, active_map.get("role")),
                            raw_org_unit=_cell(raw_row, active_map.get("org_unit"))
                            or "SIN DEPENDENCIA",
                            office_address=_cell(raw_row, active_map.get("office_address")),
                            phone=_cell(raw_row, active_map.get("phone")),
                            extension=_cell(raw_row, active_map.get("extension")),
                            mobile=_cell(raw_row, active_map.get("mobile")),
                            email=_clean_email(_cell(raw_row, active_map.get("email"))),
                        )
                    )

    if not has_any_text:
        return ("needs_ocr", doc_year, doc_month, period_inside, updated_inside, [])

    if period_inside is None and doc_month is not None:
        period_inside = f"{doc_year:04d}-{doc_month:02d}"

    return ("pdfplumber", doc_year, doc_month, period_inside, updated_inside, rows)


def parse_pending_documents(
    entity_id: str,
    reparse: bool = False,
    db_path: Path = DB_PATH,
) -> dict[str, int]:
    """Procesa los PDFs del Numeral 03 para una entidad y los guarda en SQLite."""
    conn = init_db(db_path)
    status_filter = "('pending', 'error', 'parsed')" if reparse else "('pending', 'error')"
    docs = conn.execute(
        f"""
        SELECT id, year, month, local_path
        FROM documents
        WHERE entity_id = ? AND numeral = '03' AND parse_status IN {status_filter}
        ORDER BY year ASC, month ASC, id ASC
        """,
        (entity_id,),
    ).fetchall()

    summary = {"processed": 0, "parsed": 0, "needs_ocr": 0, "error": 0, "rows": 0}

    for doc in docs:
        doc_id = int(doc["id"])
        local_path_raw = doc["local_path"]
        if not local_path_raw:
            continue
        pdf_path = Path(str(local_path_raw))
        if not pdf_path.exists():
            conn.execute(
                "UPDATE documents SET parse_status = 'error', notes = ? WHERE id = ?",
                (f"Archivo local no encontrado: {pdf_path}", doc_id),
            )
            summary["error"] += 1
            continue

        summary["processed"] += 1
        try:
            method, doc_year, doc_month, period_inside, updated_inside, rows = parse_pdf_directory(
                pdf_path=pdf_path,
                fallback_year=int(doc["year"]),
                fallback_month=int(doc["month"]) if doc["month"] is not None else None,
            )
        except Exception as exc:
            conn.execute(
                "UPDATE documents SET parse_status = 'error', notes = ? WHERE id = ?",
                (str(exc), doc_id),
            )
            summary["error"] += 1
            continue

        if method == "needs_ocr":
            conn.execute(
                """
                UPDATE documents
                SET extraction_method = 'needs_ocr',
                    parse_status = 'needs_ocr',
                    row_count = 0
                WHERE id = ?
                """,
                (doc_id,),
            )
            summary["needs_ocr"] += 1
            continue

        conn.execute("DELETE FROM directory_entries WHERE document_id = ?", (doc_id,))
        period_value = period_inside or (
            f"{doc_year:04d}-{doc_month:02d}" if doc_month is not None else None
        )

        for row in rows:
            person_id = get_or_create_person(conn, entity_id, row.raw_name)
            org_unit_id = get_or_create_org_unit(conn, entity_id, row.raw_org_unit)
            conn.execute(
                """
                INSERT INTO directory_entries (
                    entity_id, document_id, page_number, row_number,
                    year, month, period, person_id, org_unit_id,
                    raw_name, raw_role, normalized_role, raw_org_unit,
                    office_address, phone, extension, mobile, email
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(document_id, page_number, row_number) DO UPDATE SET
                    person_id = excluded.person_id,
                    org_unit_id = excluded.org_unit_id,
                    raw_name = excluded.raw_name,
                    raw_role = excluded.raw_role,
                    normalized_role = excluded.normalized_role,
                    raw_org_unit = excluded.raw_org_unit,
                    office_address = excluded.office_address,
                    phone = excluded.phone,
                    extension = excluded.extension,
                    mobile = excluded.mobile,
                    email = excluded.email
                """,
                (
                    entity_id,
                    doc_id,
                    row.page_number,
                    row.row_number,
                    doc_year,
                    doc_month,
                    period_value,
                    person_id,
                    org_unit_id,
                    row.raw_name,
                    row.raw_role,
                    normalize_text(row.raw_role),
                    row.raw_org_unit,
                    row.office_address,
                    row.phone,
                    row.extension,
                    row.mobile,
                    row.email,
                ),
            )

        conn.execute(
            """
            UPDATE documents
            SET period_inside_pdf = ?,
                updated_inside_pdf = ?,
                extraction_method = ?,
                parse_status = 'parsed',
                row_count = ?
            WHERE id = ?
            """,
            (period_inside, updated_inside, method, len(rows), doc_id),
        )
        summary["parsed"] += 1
        summary["rows"] += len(rows)

    refresh_people_periods(conn, entity_id)
    conn.commit()
    conn.close()
    return summary


def parse_args() -> argparse.Namespace:
    """Procesa argumentos CLI del parser de Numeral 03."""
    parser = argparse.ArgumentParser(description="Parser determinístico de Numeral 03")
    parser.add_argument("--entity", default="gt-muni-quetzaltenango", help="ID de la entidad")
    parser.add_argument("--reparse", action="store_true", help="Reprocesar documentos ya parseados")
    return parser.parse_args()


def main() -> None:
    """Punto de entrada CLI del parser de Numeral 03."""
    args = parse_args()
    summary = parse_pending_documents(entity_id=args.entity, reparse=args.reparse)
    print(f"Parser Numeral 03 [{args.entity}]: {summary}")


if __name__ == "__main__":
    main()
