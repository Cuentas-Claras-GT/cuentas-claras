"""Extracción OCR/multimodal página por página con Gemini (`gemini-3.5-flash-lite`)."""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
import sqlite3
import time
from pathlib import Path

import pypdfium2 as pdfium
import requests

from src.adapters.ocr.prompts import PROMPT_03_PAGE, PROMPT_04_PAGE
from src.adapters.ocr.usage import PageUsage, extract_usage_metadata, record_page_usage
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
from src.domain.settings import DB_PATH, load_dotenv_if_present

DEFAULT_MODEL = os.environ.get("GEMINI_OCR_MODEL", "gemini-3.5-flash-lite")
API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
RENDER_DPI = 150
RETRY_BACKOFF_SECONDS = (5, 15, 30)
_PERIOD_RE = re.compile(r"^\d{4}-\d{2}$")


def _as_str(val: object) -> str:
    if val is None:
        return ""
    return clean_whitespace(str(val))


def _as_int(val: object, default: int = 0) -> int:
    if isinstance(val, bool):
        return default
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return int(val)
    text = _as_str(val)
    return int(text) if text.isdigit() else default


def _as_float(val: object) -> float:
    if isinstance(val, bool) or val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return round(float(val), 2)
    return parse_gtq_amount(str(val))


def _resolve_period(
    raw_period: object,
    title_web: str,
    fallback_year: int,
    fallback_month: int | None,
) -> str | None:
    text = _as_str(raw_period)
    if _PERIOD_RE.match(text):
        return text
    if text:
        _, _, parsed = parse_period_text(text, fallback_year=fallback_year)
        if parsed:
            return parsed
    _, _, title_parsed = parse_period_text(title_web, fallback_year=fallback_year)
    if title_parsed:
        return title_parsed
    if fallback_month is not None:
        return f"{fallback_year:04d}-{fallback_month:02d}"
    return None


def render_pdf_pages_png(pdf_path: Path, dpi: int = RENDER_DPI) -> list[bytes]:
    """Renderiza cada página de un PDF a JPEG a `dpi` DPI."""
    pdf = pdfium.PdfDocument(pdf_path)
    scale = dpi / 72.0
    images: list[bytes] = []
    try:
        for idx in range(len(pdf)):
            bitmap = pdf[idx].render(scale=scale)
            pil_img = bitmap.to_pil().convert("RGB")
            buf = io.BytesIO()
            pil_img.save(buf, format="JPEG", quality=85)
            images.append(buf.getvalue())
    finally:
        pdf.close()
    return images


def call_gemini_image(
    png_bytes: bytes,
    page_number: int,
    numeral: str,
    model: str,
    api_key: str,
) -> tuple[dict[str, object], PageUsage]:
    """Envía una imagen PNG de una página a Gemini con reintentos ante 429/503."""
    template = PROMPT_03_PAGE if numeral == "03" else PROMPT_04_PAGE
    prompt = template.format(page_number=page_number)
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "inline_data": {
                            "mime_type": "image/jpeg",
                            "data": base64.b64encode(png_bytes).decode("ascii"),
                        }
                    },
                    {"text": prompt},
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "maxOutputTokens": 32768,
            "thinkingConfig": {"thinkingLevel": "low"},
        },
    }

    url = f"{API_BASE}/{model}:generateContent"
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}

    resp: requests.Response | None = None
    for attempt in range(len(RETRY_BACKOFF_SECONDS) + 1):
        resp = requests.post(url, headers=headers, json=payload, timeout=180)
        if resp.status_code not in {429, 503} or attempt == len(RETRY_BACKOFF_SECONDS):
            break
        time.sleep(RETRY_BACKOFF_SECONDS[attempt])

    assert resp is not None
    if not resp.ok:
        msg = f"Gemini HTTP {resp.status_code}: {resp.text[:300]}"
        raise RuntimeError(msg)

    body = resp.json()
    candidates = body.get("candidates") if isinstance(body, dict) else None
    if not isinstance(candidates, list) or not candidates:
        msg = f"Sin candidatos en página {page_number}: {str(body)[:250]}"
        raise ValueError(msg)

    first = candidates[0]
    content = first.get("content") if isinstance(first, dict) else None
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list) or not parts:
        msg = f"Respuesta sin parts en página {page_number}"
        raise ValueError(msg)

    raw_text = _as_str(parts[0].get("text") if isinstance(parts[0], dict) else "")
    if raw_text.startswith("```"):
        raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.DOTALL)

    parsed = json.loads(raw_text)
    if not isinstance(parsed, dict):
        msg = f"JSON devuelto en página {page_number} no es un objeto"
        raise ValueError(msg)
    usage = extract_usage_metadata(body if isinstance(body, dict) else {}, model)
    return (parsed, usage)


def _save_numeral_03_rows(
    conn: sqlite3.Connection,
    entity_id: str,
    doc_id: int,
    doc_year: int,
    doc_month: int | None,
    period_val: str | None,
    page_rows: list[tuple[int, dict[str, object]]],
) -> int:
    conn.execute("DELETE FROM directory_entries WHERE document_id = ?", (doc_id,))
    inserted = 0
    for idx, (page_num, item) in enumerate(page_rows, start=1):
        raw_name = _as_str(item.get("raw_name"))
        if not is_valid_person_name(normalize_person_name(raw_name)):
            continue

        row_num = _as_int(item.get("row_number"), idx)
        raw_role = _as_str(item.get("raw_role"))
        raw_org = _as_str(item.get("raw_org_unit")) or "SIN DEPENDENCIA"
        person_id = get_or_create_person(conn, entity_id, raw_name)
        org_unit_id = get_or_create_org_unit(conn, entity_id, raw_org)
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
                raw_org_unit = excluded.raw_org_unit
            """,
            (
                entity_id,
                doc_id,
                page_num,
                row_num,
                doc_year,
                doc_month,
                period_val,
                person_id,
                org_unit_id,
                raw_name,
                raw_role,
                normalize_text(raw_role),
                raw_org,
                _as_str(item.get("office_address")),
                _as_str(item.get("phone")),
                _as_str(item.get("extension")),
                _as_str(item.get("mobile")),
                _as_str(item.get("email")).lower(),
            ),
        )
        inserted += 1
    return inserted


def _save_numeral_04_rows(
    conn: sqlite3.Connection,
    entity_id: str,
    doc_id: int,
    doc_year: int,
    doc_month: int | None,
    period_val: str | None,
    record_type: str,
    page_rows: list[tuple[int, dict[str, object]]],
) -> int:
    conn.execute("DELETE FROM remuneration_entries WHERE document_id = ?", (doc_id,))
    inserted = 0
    for idx, (page_num, item) in enumerate(page_rows, start=1):
        raw_name = _as_str(item.get("raw_name"))
        if not is_valid_person_name(normalize_person_name(raw_name)):
            continue

        inserted += 1
        row_num = _as_int(item.get("row_number"), idx)
        raw_role = _as_str(item.get("raw_role"))
        raw_org = _as_str(item.get("raw_org_unit")) or "SIN DEPENDENCIA"
        renglon = normalize_renglon(_as_str(item.get("renglon")).strip("\"'"))
        person_id = get_or_create_person(conn, entity_id, raw_name)
        org_unit_id = get_or_create_org_unit(conn, entity_id, raw_org)
        total_income = _as_float(item.get("total_income_gtq"))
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
                inserted,
                page_num,
                row_num,
                doc_year,
                doc_month,
                period_val,
                record_type,
                person_id,
                org_unit_id,
                renglon,
                raw_name,
                raw_role,
                normalize_text(raw_role),
                raw_org,
                _as_int(item.get("sessions_count")),
                _as_float(item.get("dietas_gtq")),
                _as_float(item.get("base_salary_gtq")),
                _as_float(item.get("bonuses_gtq")),
                _as_float(item.get("representation_gtq")),
                total_income,
                _as_float(item.get("total_deductions_gtq")),
                _as_float(item.get("net_pay_gtq")),
                _as_float(item.get("viaticos_gtq")),
                f"{total_income:.2f}" if total_income > 0.0 else "",
            ),
        )
    return inserted


def _process_single_doc(
    conn: sqlite3.Connection,
    entity_id: str,
    doc: sqlite3.Row,
    model: str,
    api_key: str,
) -> tuple[str, int, int, float]:
    doc_id = int(doc["id"])
    doc_numeral = str(doc["numeral"])
    doc_year = int(doc["year"])
    doc_month = int(doc["month"]) if doc["month"] is not None else None
    title_web = str(doc["title_web"])
    method = f"gemini:{model}:page-png"

    images = render_pdf_pages_png(Path(str(doc["local_path"])))
    collected: list[tuple[int, dict[str, object]]] = []
    period_raw: object = None
    updated_val: str | None = None
    detected_type = ""
    any_expected = False
    rec_type = "dietas" if "DIETA" in normalize_text(title_web) else "planilla"
    in_tok = 0
    out_tok = 0
    cost_usd = 0.0

    for page_num, png_bytes in enumerate(images, start=1):
        res, page_usage = call_gemini_image(
            png_bytes, page_num, doc_numeral, model=model, api_key=api_key
        )
        record_page_usage(conn, entity_id, doc_id, page_num, model, page_usage)
        in_tok += page_usage.prompt_tokens
        out_tok += page_usage.candidates_tokens + page_usage.thoughts_tokens
        cost_usd += page_usage.estimated_cost_usd
        if period_raw is None and res.get("period_inside_pdf"):
            period_raw = res.get("period_inside_pdf")
        if updated_val is None and res.get("updated_inside_pdf"):
            updated_val = _as_str(res.get("updated_inside_pdf")) or None
        if not detected_type:
            detected_type = _as_str(res.get("detected_document_type"))
        if bool(res.get("is_expected_numeral", True)):
            any_expected = True
        raw_rows = res.get("rows")
        if isinstance(raw_rows, list):
            for item in raw_rows:
                if isinstance(item, dict):
                    collected.append((page_num, item))

    period_val = _resolve_period(period_raw, title_web, doc_year, doc_month)
    if not any_expected and not collected:
        conn.execute(
            """
            UPDATE documents
            SET period_inside_pdf = ?, updated_inside_pdf = ?,
                extraction_method = ?, parse_status = 'wrong_document',
                row_count = 0, notes = ?
            WHERE id = ?
            """,
            (period_val, updated_val, method, f"Fuera de numeral: {detected_type}", doc_id),
        )
        return ("wrong_document", in_tok, out_tok, cost_usd)

    if doc_numeral == "03":
        row_count = _save_numeral_03_rows(
            conn, entity_id, doc_id, doc_year, doc_month, period_val, collected
        )
    else:
        row_count = _save_numeral_04_rows(
            conn, entity_id, doc_id, doc_year, doc_month, period_val, rec_type, collected
        )

    conn.execute(
        """
        UPDATE documents
        SET period_inside_pdf = ?, updated_inside_pdf = ?,
            extraction_method = ?, parse_status = 'parsed', row_count = ?, notes = NULL
        WHERE id = ?
        """,
        (period_val, updated_val, method, row_count, doc_id),
    )
    return ("parsed", in_tok, out_tok, cost_usd)


def process_ocr_documents(
    entity_id: str,
    numeral: str | None = None,
    model: str = DEFAULT_MODEL,
    limit: int | None = None,
    doc_id: int | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, int | float]:
    """Procesa documentos pendientes de OCR (o uno específico por `--doc-id`) usando Gemini."""
    load_dotenv_if_present()
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        msg = "Falta GEMINI_API_KEY o GOOGLE_API_KEY en el entorno"
        raise RuntimeError(msg)

    conn = init_db(db_path)
    where = ["entity_id = ?"]
    params: list[object] = [entity_id]
    if doc_id is not None:
        where.append("id = ?")
        params.append(doc_id)
    else:
        where.append("parse_status = 'needs_ocr'")
        if numeral:
            where.append("numeral = ?")
            params.append(numeral)
        else:
            where.append("numeral IN ('03', '04')")

    limit_sql = f"LIMIT {int(limit)}" if limit and limit > 0 else ""
    docs = conn.execute(
        f"""
        SELECT id, numeral, year, month, title_web, local_path
        FROM documents
        WHERE {" AND ".join(where)}
        ORDER BY year DESC, month DESC, id ASC
        {limit_sql}
        """,
        params,
    ).fetchall()

    stats: dict[str, int | float] = {
        "processed": 0,
        "parsed": 0,
        "wrong_document": 0,
        "error": 0,
        "prompt_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "estimated_cost_usd": 0.0,
    }
    for doc in docs:
        cur_id = int(doc["id"])
        if not Path(str(doc["local_path"] or "")).exists():
            stats["error"] = int(stats["error"]) + 1
            continue
        stats["processed"] = int(stats["processed"]) + 1
        try:
            outcome, in_tok, out_tok, doc_cost = _process_single_doc(
                conn, entity_id, doc, model=model, api_key=api_key
            )
            stats[outcome] = int(stats[outcome]) + 1
            stats["prompt_tokens"] = int(stats["prompt_tokens"]) + in_tok
            stats["output_tokens"] = int(stats["output_tokens"]) + out_tok
            stats["total_tokens"] = int(stats["total_tokens"]) + in_tok + out_tok
            stats["estimated_cost_usd"] = round(float(stats["estimated_cost_usd"]) + doc_cost, 6)
        except Exception as exc:
            conn.execute(
                "UPDATE documents SET parse_status = 'error', notes = ? WHERE id = ?",
                (f"OCR {model}: {exc}", cur_id),
            )
            stats["error"] = int(stats["error"]) + 1

    refresh_people_periods(conn, entity_id)
    conn.commit()
    conn.close()
    return stats


def parse_args() -> argparse.Namespace:
    """Procesa argumentos CLI del extractor OCR con Gemini."""
    parser = argparse.ArgumentParser(description="Extractor OCR página por página con Gemini")
    parser.add_argument("--entity", default="gt-muni-cabrican", help="ID de la entidad")
    parser.add_argument("--numeral", default="", help="Numeral opcional (03 o 04)")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Modelo Gemini a utilizar")
    parser.add_argument("--limit", type=int, default=0, help="Máximo de PDFs a procesar")
    parser.add_argument("--doc-id", type=int, default=0, help="ID específico de documento")
    return parser.parse_args()


def main() -> None:
    """Punto de entrada CLI."""
    args = parse_args()
    stats = process_ocr_documents(
        entity_id=args.entity,
        numeral=args.numeral.strip() or None,
        model=args.model,
        limit=args.limit if args.limit > 0 else None,
        doc_id=args.doc_id if args.doc_id > 0 else None,
    )
    print(f"OCR Gemini [{args.entity} model={args.model}]: {stats}")


if __name__ == "__main__":
    main()
