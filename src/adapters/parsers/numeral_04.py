"""Parser determinístico para Numeral 04 — Remuneraciones y dietas."""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from pathlib import Path

import pdfplumber

from src.adapters.parsers.numeral_03 import extract_header_metadata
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
    normalize_renglon,
    normalize_text,
    parse_gtq_amount,
    parse_period_text,
)
from src.domain.settings import DB_PATH


@dataclass(frozen=True)
class RemunColumnMap:
    """Índices detectados dinámicamente para planillas y dietas."""

    row_no: int
    renglon: int | None
    name: int
    role: int
    org_unit: int | None
    sessions: int | None
    dietas: int | None
    base_salary: int | None
    representation: int | None
    total_income: int | None
    total_deductions: int | None
    net_pay: int | None
    viaticos: int | None
    bonus_cols: tuple[int, ...] = field(default_factory=tuple)


TEN_COL_MAP = RemunColumnMap(
    row_no=0,
    renglon=1,
    name=2,
    role=3,
    org_unit=4,
    sessions=None,
    dietas=None,
    base_salary=6,
    representation=None,
    total_income=7,
    total_deductions=8,
    net_pay=9,
    viaticos=None,
    bonus_cols=(),
)


@dataclass(frozen=True)
class ParsedRemunRow:
    """Fila estructurada de remuneración o dieta."""

    page_number: int
    row_number: int
    renglon: str
    raw_name: str
    raw_role: str
    raw_org_unit: str
    sessions_count: int
    dietas_gtq: float
    base_salary_gtq: float
    bonuses_gtq: float
    representation_gtq: float
    total_income_gtq: float
    total_deductions_gtq: float
    net_pay_gtq: float
    viaticos_gtq: float
    raw_total_income: str


def _header_variants(raw_cell: str | None) -> tuple[str, str, str]:
    """Genera variantes normalizadas (directa, invertida por carácter e invertida por línea)."""
    norm = normalize_text(raw_cell)
    compact = norm.replace(" ", "")
    char_rev = compact[::-1]
    lines = (raw_cell or "").splitlines()
    line_rev = "".join(normalize_text(line).replace(" ", "") for line in reversed(lines))
    return (compact, char_rev, line_rev)


def _any_match(variants: tuple[str, str, str], keywords: tuple[str, ...]) -> bool:
    return any(kw in v for v in variants for kw in keywords)


def detect_remun_columns(row: list[str | None]) -> RemunColumnMap | None:
    """Detecta columnas de tabla para formatos de planilla, dietas y encabezados verticales."""
    norms = [normalize_text(cell) for cell in row]
    joined = " | ".join(norms)
    has_name_col = any(k in joined for k in ("NOMBRE", "EMPLEADO", "SERVIDOR"))
    has_role_col = "CARGO" in joined or "PUESTO" in joined
    if not has_name_col or not has_role_col:
        return None

    indices: dict[str, int] = {}
    bonus_cols: list[int] = []
    for idx, raw_cell in enumerate(row):
        cell = norms[idx]
        variants = _header_variants(raw_cell)
        if cell in {"NO.", "NO", "#"} or cell.startswith("NO."):
            indices["row_no"] = idx
        elif _any_match(variants, ("RENGLON",)):
            indices["renglon"] = idx
        elif "name" not in indices and _any_match(variants, ("NOMBRES", "NOMBRE", "EMPLEADO")):
            indices["name"] = idx
        elif "role" not in indices and _any_match(variants, ("CARGO", "PUESTO")):
            indices["role"] = idx
        elif _any_match(variants, ("DEPENDENCIA",)):
            indices["org_unit"] = idx
        elif _any_match(variants, ("SESIONES",)):
            indices["sessions"] = idx
        elif _any_match(variants, ("DIETAS",)):
            indices["dietas"] = idx
        elif _any_match(variants, ("SUELDOBASE", "SALARIO")) or cell == "MONTO":
            indices["base_salary"] = idx
        elif _any_match(variants, ("HONORARIO", "SERVICIOSTECNICOS")):
            if "base_salary" in indices:
                bonus_cols.append(idx)
            else:
                indices["base_salary"] = idx
        elif _any_match(variants, ("REPRESENTACION",)):
            indices["representation"] = idx
        elif _any_match(variants, ("TOTALINGRESO", "INGRESOTOTAL")) or (
            "total_income" not in indices and variants[0] == "TOTAL"
        ):
            indices["total_income"] = idx
        elif _any_match(variants, ("TOTALDESCUENTO", "DESCUENTOTOTAL")):
            indices["total_deductions"] = idx
        elif _any_match(variants, ("LIQUIDO",)):
            indices["net_pay"] = idx
        elif _any_match(variants, ("VIATICO",)):
            indices["viaticos"] = idx
        elif _any_match(
            variants,
            (
                "BONO",
                "BONIFICACION",
                "INCENTIVO",
                "COMPLEMENTO",
                "COMPLMENTO",
                "ANTIGUEDAD",
                "FUNERARIO",
                "OTRAS",
                "HORASEXTRA",
            ),
        ) or (
            cell == ""
            and bonus_cols
            and idx == bonus_cols[-1] + 1
            and "total_income" not in indices
        ):
            bonus_cols.append(idx)

    if "name" not in indices or "role" not in indices:
        return None

    return RemunColumnMap(
        row_no=indices.get("row_no", 0),
        renglon=indices.get("renglon"),
        name=indices["name"],
        role=indices["role"],
        org_unit=indices.get("org_unit"),
        sessions=indices.get("sessions"),
        dietas=indices.get("dietas"),
        base_salary=indices.get("base_salary"),
        representation=indices.get("representation"),
        total_income=indices.get("total_income"),
        total_deductions=indices.get("total_deductions"),
        net_pay=indices.get("net_pay"),
        viaticos=indices.get("viaticos"),
        bonus_cols=tuple(bonus_cols),
    )


def _cell(row: list[str | None], idx: int | None) -> str:
    if idx is None or idx < 0 or idx >= len(row):
        return ""
    return clean_whitespace(row[idx])


def _int_cell(row: list[str | None], idx: int | None) -> int:
    val = _cell(row, idx)
    return int(val) if val.isdigit() else 0


def _extract_rows_from_tables(
    tables: list[list[list[str | None]]],
    page_num: int,
    col_map: RemunColumnMap | None,
) -> tuple[list[ParsedRemunRow], RemunColumnMap | None]:
    """Extrae filas estructuradas desde un conjunto de tablas de una página."""
    extracted: list[ParsedRemunRow] = []
    active_map = col_map
    for table in tables:
        for raw_row in table:
            detected = detect_remun_columns(raw_row)
            if detected is not None:
                active_map = detected
                continue
            use_ten_col = (
                len(raw_row) == 10
                and active_map is not None
                and active_map.total_income is not None
                and active_map.total_income >= 10
            )
            row_map = TEN_COL_MAP if use_ten_col else active_map
            if row_map is None:
                continue

            row_no_text = _cell(raw_row, row_map.row_no)
            if not row_no_text.isdigit():
                continue

            raw_name = _cell(raw_row, row_map.name)
            if not is_valid_person_name(normalize_person_name(raw_name)):
                continue

            renglon = normalize_renglon(_cell(raw_row, row_map.renglon))
            bonuses = round(
                sum(parse_gtq_amount(_cell(raw_row, b_idx)) for b_idx in row_map.bonus_cols),
                2,
            )
            dietas_val = parse_gtq_amount(_cell(raw_row, row_map.dietas))
            base_val = parse_gtq_amount(_cell(raw_row, row_map.base_salary))
            repr_val = parse_gtq_amount(_cell(raw_row, row_map.representation))
            raw_total = _cell(raw_row, row_map.total_income)
            total_val = parse_gtq_amount(raw_total)
            if total_val == 0.0 and not raw_total:
                total_val = round(dietas_val + base_val + bonuses + repr_val, 2)
            extracted.append(
                ParsedRemunRow(
                    page_number=page_num,
                    row_number=int(row_no_text),
                    renglon=renglon,
                    raw_name=raw_name,
                    raw_role=_cell(raw_row, row_map.role),
                    raw_org_unit=_cell(raw_row, row_map.org_unit) or "SIN DEPENDENCIA",
                    sessions_count=_int_cell(raw_row, row_map.sessions),
                    dietas_gtq=dietas_val,
                    base_salary_gtq=base_val,
                    bonuses_gtq=bonuses,
                    representation_gtq=repr_val,
                    total_income_gtq=total_val,
                    total_deductions_gtq=parse_gtq_amount(_cell(raw_row, row_map.total_deductions)),
                    net_pay_gtq=parse_gtq_amount(_cell(raw_row, row_map.net_pay)),
                    viaticos_gtq=parse_gtq_amount(_cell(raw_row, row_map.viaticos)),
                    raw_total_income=raw_total,
                )
            )
    return (extracted, active_map)


def parse_pdf_remunerations(
    pdf_path: Path,
    title_web: str,
    fallback_year: int,
    fallback_month: int | None,
) -> tuple[str, str, int, int | None, str | None, str | None, list[ParsedRemunRow]]:
    """Extrae filas de remuneraciones o dietas desde un PDF nativo."""
    rows: list[ParsedRemunRow] = []
    period_inside: str | None = None
    updated_inside: str | None = None
    doc_year = fallback_year
    doc_month = fallback_month
    has_any_text = False
    col_map: RemunColumnMap | None = None
    record_type = "dietas" if "DIETA" in normalize_text(title_web) else "planilla"

    with pdfplumber.open(pdf_path) as pdf:
        for page_num, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""
            if text.strip():
                has_any_text = True
            if page_num == 1 and text:
                norm_page = normalize_text(text)
                if "DIETAS DEL" in norm_page or "TOTAL DE SESIONES" in norm_page:
                    record_type = "dietas"
                hdr_year, hdr_month, period_inside, updated_inside = extract_header_metadata(
                    text,
                    fallback_year=fallback_year,
                )
                if hdr_year is not None:
                    doc_year = hdr_year
                if hdr_month is not None:
                    doc_month = hdr_month

            page_rows, col_map = _extract_rows_from_tables(
                page.extract_tables(),
                page_num,
                col_map,
            )
            if not page_rows and text.strip():
                fallback_tables = page.extract_tables(
                    table_settings={"vertical_strategy": "lines", "horizontal_strategy": "text"}
                )
                page_rows, col_map = _extract_rows_from_tables(
                    fallback_tables,
                    page_num,
                    col_map,
                )
            rows.extend(page_rows)

    if not has_any_text:
        return ("needs_ocr", record_type, doc_year, doc_month, period_inside, updated_inside, [])

    if period_inside is None:
        _, title_month, title_period = parse_period_text(title_web, fallback_year=doc_year)
        if title_month is not None and doc_month is None:
            doc_month = title_month
        if title_period is not None:
            period_inside = title_period
        elif doc_month is not None:
            period_inside = f"{doc_year:04d}-{doc_month:02d}"

    return ("pdfplumber", record_type, doc_year, doc_month, period_inside, updated_inside, rows)


def parse_pending_documents(
    entity_id: str,
    reparse: bool = False,
    db_path: Path = DB_PATH,
) -> dict[str, int]:
    """Procesa los PDFs del Numeral 04 para una entidad y los guarda en SQLite."""
    conn = init_db(db_path)
    status_filter = "('pending', 'error', 'parsed')" if reparse else "('pending', 'error')"
    docs = conn.execute(
        f"""
        SELECT id, year, month, title_web, local_path
        FROM documents
        WHERE entity_id = ? AND numeral = '04' AND parse_status IN {status_filter}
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
            method, record_type, doc_year, doc_month, period_inside, updated_inside, rows = (
                parse_pdf_remunerations(
                    pdf_path=pdf_path,
                    title_web=str(doc["title_web"]),
                    fallback_year=int(doc["year"]),
                    fallback_month=int(doc["month"]) if doc["month"] is not None else None,
                )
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
                SET extraction_method = 'needs_ocr', parse_status = 'needs_ocr', row_count = 0
                WHERE id = ?
                """,
                (doc_id,),
            )
            summary["needs_ocr"] += 1
            continue

        conn.execute("DELETE FROM remuneration_entries WHERE document_id = ?", (doc_id,))
        period_value = period_inside or (
            f"{doc_year:04d}-{doc_month:02d}" if doc_month is not None else None
        )

        for entry_index, row in enumerate(rows, start=1):
            person_id = get_or_create_person(conn, entity_id, row.raw_name)
            org_unit_id = get_or_create_org_unit(conn, entity_id, row.raw_org_unit)
            conn.execute(
                """
                INSERT INTO remuneration_entries (
                    entity_id, document_id, entry_index, page_number, row_number,
                    year, month, period, record_type, person_id, org_unit_id,
                    renglon, raw_name, raw_role, normalized_role, raw_org_unit,
                    sessions_count, dietas_gtq, base_salary_gtq, bonuses_gtq,
                    representation_gtq, total_income_gtq, total_deductions_gtq,
                    net_pay_gtq, viaticos_gtq, raw_total_income
                )
                VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                (
                    entity_id,
                    doc_id,
                    entry_index,
                    row.page_number,
                    row.row_number,
                    doc_year,
                    doc_month,
                    period_value,
                    record_type,
                    person_id,
                    org_unit_id,
                    row.renglon,
                    row.raw_name,
                    row.raw_role,
                    normalize_text(row.raw_role),
                    row.raw_org_unit,
                    row.sessions_count,
                    row.dietas_gtq,
                    row.base_salary_gtq,
                    row.bonuses_gtq,
                    row.representation_gtq,
                    row.total_income_gtq,
                    row.total_deductions_gtq,
                    row.net_pay_gtq,
                    row.viaticos_gtq,
                    row.raw_total_income,
                ),
            )

        conn.execute(
            """
            UPDATE documents
            SET period_inside_pdf = ?, updated_inside_pdf = ?,
                extraction_method = ?, parse_status = 'parsed', row_count = ?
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
    """Procesa argumentos CLI del parser de Numeral 04."""
    parser = argparse.ArgumentParser(description="Parser determinístico de Numeral 04")
    parser.add_argument("--entity", default="gt-muni-quetzaltenango", help="ID de la entidad")
    parser.add_argument("--reparse", action="store_true", help="Reprocesar documentos ya parseados")
    return parser.parse_args()


def main() -> None:
    """Punto de entrada CLI del parser de Numeral 04."""
    args = parse_args()
    summary = parse_pending_documents(entity_id=args.entity, reparse=args.reparse)
    print(f"Parser Numeral 04 [{args.entity}]: {summary}")


if __name__ == "__main__":
    main()
