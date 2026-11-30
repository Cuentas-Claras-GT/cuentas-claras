"""Extracción OCR/multimodal local página por página con Ollama (costo $0.00)."""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

from src.adapters.ocr.gemini import (
    _as_str,
    _resolve_period,
    _save_numeral_03_rows,
    _save_numeral_04_rows,
    render_pdf_pages_png,
)
from src.adapters.ocr.prompts import PROMPT_03_PAGE, PROMPT_04_PAGE
from src.adapters.persistence.db import init_db, refresh_people_periods
from src.domain.normalize import normalize_text
from src.domain.settings import DB_PATH

DEFAULT_OLLAMA_URL = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
DEFAULT_OLLAMA_MODEL = os.environ.get("OLLAMA_OCR_MODEL", "qwen2.5vl:7b")
OLLAMA_RENDER_DPI = 120


def _parse_ollama_json_content(raw_text: str) -> dict[str, object]:
    """Limpia cercas markdown opcionales y parsea la respuesta JSON de Ollama."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.DOTALL).strip()
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        msg = "El JSON devuelto por Ollama no es un objeto"
        raise ValueError(msg)
    return parsed


def call_ollama_image(
    img_bytes: bytes,
    page_number: int,
    numeral: str,
    model: str = DEFAULT_OLLAMA_MODEL,
    base_url: str = DEFAULT_OLLAMA_URL,
) -> dict[str, object]:
    """Envía una página JPEG al endpoint local `/api/chat` de Ollama."""
    template = PROMPT_03_PAGE if numeral == "03" else PROMPT_04_PAGE
    prompt = template.format(page_number=page_number)
    payload = {
        "model": model,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0, "repeat_penalty": 1.15, "num_ctx": 8192, "num_predict": 4096},
        "messages": [
            {
                "role": "user",
                "content": prompt,
                "images": [base64.b64encode(img_bytes).decode("ascii")],
            }
        ],
    }
    url = f"{base_url.rstrip('/')}/api/chat"
    resp = requests.post(url, json=payload, timeout=180)
    if not resp.ok:
        msg = f"Ollama HTTP {resp.status_code}: {resp.text[:300]}"
        raise RuntimeError(msg)
    body = resp.json()
    message = body.get("message") if isinstance(body, dict) else None
    raw_content = message.get("content") if isinstance(message, dict) else ""
    return _parse_ollama_json_content(str(raw_content or ""))


def _infer_page_safe(
    img_bytes: bytes,
    page_num: int,
    doc_numeral: str,
    model: str,
    base_url: str,
) -> tuple[int, dict[str, object] | None]:
    try:
        res = call_ollama_image(img_bytes, page_num, doc_numeral, model=model, base_url=base_url)
        return (page_num, res)
    except (ValueError, json.JSONDecodeError, requests.RequestException, RuntimeError):
        return (page_num, None)


def _process_single_doc(
    conn: sqlite3.Connection,
    entity_id: str,
    doc: sqlite3.Row,
    model: str,
    base_url: str,
    page_workers: int = 2,
) -> tuple[str, int]:
    doc_id = int(doc["id"])
    doc_numeral = str(doc["numeral"])
    doc_year = int(doc["year"])
    doc_month = int(doc["month"]) if doc["month"] is not None else None
    title_web = str(doc["title_web"])
    method = f"ollama:{model}:page-jpeg"

    images = render_pdf_pages_png(Path(str(doc["local_path"])), dpi=OLLAMA_RENDER_DPI)
    collected: list[tuple[int, dict[str, object]]] = []
    period_raw: object = None
    updated_val: str | None = None
    detected_type = ""
    any_expected = False
    rec_type = "dietas" if "DIETA" in normalize_text(title_web) else "planilla"

    page_results: list[tuple[int, dict[str, object] | None]] = []
    workers = max(1, page_workers)
    if workers == 1 or len(images) <= 1:
        for page_num, img_bytes in enumerate(images, start=1):
            page_results.append(_infer_page_safe(img_bytes, page_num, doc_numeral, model, base_url))
    else:
        with ThreadPoolExecutor(max_workers=min(workers, len(images))) as pool:
            futs = [
                pool.submit(_infer_page_safe, img_bytes, page_num, doc_numeral, model, base_url)
                for page_num, img_bytes in enumerate(images, start=1)
            ]
            for fut in as_completed(futs):
                page_results.append(fut.result())
        page_results.sort(key=lambda item: item[0])

    page_errors = 0
    for page_num, res in page_results:
        if res is None:
            page_errors += 1
            continue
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

    if images and page_errors == len(images) and not collected:
        msg = f"Todas las páginas ({page_errors}) fallaron al parsear"
        raise RuntimeError(msg)

    period_val = _resolve_period(period_raw, title_web, doc_year, doc_month)
    if not any_expected and not collected:
        conn.execute(
            "UPDATE documents SET period_inside_pdf = ?, updated_inside_pdf = ?, "
            "extraction_method = ?, parse_status = 'wrong_document', row_count = 0, "
            "notes = ? WHERE id = ?",
            (period_val, updated_val, method, f"Fuera de numeral: {detected_type}", doc_id),
        )
        return ("wrong_document", 0)

    if doc_numeral == "03":
        row_count = _save_numeral_03_rows(
            conn, entity_id, doc_id, doc_year, doc_month, period_val, collected
        )
    else:
        row_count = _save_numeral_04_rows(
            conn, entity_id, doc_id, doc_year, doc_month, period_val, rec_type, collected
        )

    notes = f"Páginas omitidas por error: {page_errors}" if page_errors else None
    conn.execute(
        "UPDATE documents SET period_inside_pdf = ?, updated_inside_pdf = ?, "
        "extraction_method = ?, parse_status = 'parsed', row_count = ?, notes = ? "
        "WHERE id = ?",
        (period_val, updated_val, method, row_count, notes, doc_id),
    )
    return ("parsed", row_count)


def process_ollama_ocr_documents(
    entity_id: str | None = None,
    numeral: str | None = None,
    model: str = DEFAULT_OLLAMA_MODEL,
    limit: int | None = None,
    doc_id: int | None = None,
    db_path: Path = DB_PATH,
    base_url: str = DEFAULT_OLLAMA_URL,
    page_workers: int = 2,
) -> dict[str, int]:
    """Procesa documentos pendientes de OCR usando un modelo multimodal local en Ollama."""
    conn = init_db(db_path)
    where: list[str] = []
    params: list[object] = []
    if entity_id:
        where.append("entity_id = ?")
        params.append(entity_id)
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
        f"SELECT id, entity_id, numeral, year, month, title_web, local_path FROM documents "
        f"WHERE {' AND '.join(where)} ORDER BY year DESC, month DESC, id ASC {limit_sql}",
        params,
    ).fetchall()

    total_docs = len(docs)
    stats = {"processed": 0, "parsed": 0, "wrong_document": 0, "error": 0, "rows": 0}
    touched_entities: set[str] = set()
    for idx, doc in enumerate(docs, start=1):
        cur_id = int(doc["id"])
        doc_entity_id = str(doc["entity_id"])
        if not Path(str(doc["local_path"] or "")).exists():
            stats["error"] += 1
            continue
        stats["processed"] += 1
        touched_entities.add(doc_entity_id)
        try:
            outcome, rows = _process_single_doc(
                conn, doc_entity_id, doc, model=model, base_url=base_url, page_workers=page_workers
            )
            stats[outcome] += 1
            stats["rows"] += rows
            print(
                f"[{idx}/{total_docs}] {doc_entity_id} id={cur_id} "
                f"num={doc['numeral']} {doc['year']} -> {outcome} ({rows} filas)"
            )
        except Exception as exc:
            conn.execute(
                "UPDATE documents SET parse_status = 'error', notes = ? WHERE id = ?",
                (f"Ollama {model}: {exc}", cur_id),
            )
            stats["error"] += 1
            print(f"[{idx}/{total_docs}] {doc_entity_id} id={cur_id} -> error ({exc})")
        conn.commit()

    for eid in sorted(touched_entities):
        refresh_people_periods(conn, eid)
    conn.commit()
    conn.close()
    return stats


def main() -> None:
    """Punto de entrada CLI para OCR local con Ollama."""
    parser = argparse.ArgumentParser(description="Extractor OCR local con Ollama")
    parser.add_argument("--entity", default="", help="ID de entidad (vacío = todas)")
    parser.add_argument("--numeral", default="", help="Numeral opcional (03 o 04)")
    parser.add_argument("--model", default=DEFAULT_OLLAMA_MODEL, help="Modelo Ollama")
    parser.add_argument("--limit", type=int, default=0, help="Máximo de PDFs a procesar")
    parser.add_argument("--doc-id", type=int, default=0, help="ID específico de documento")
    parser.add_argument("--url", default=DEFAULT_OLLAMA_URL, help="URL base de Ollama")
    parser.add_argument("--workers", type=int, default=2, help="Páginas en paralelo (default: 2)")
    args = parser.parse_args()
    stats = process_ollama_ocr_documents(
        entity_id=args.entity.strip() or None,
        numeral=args.numeral.strip() or None,
        model=args.model,
        limit=args.limit if args.limit > 0 else None,
        doc_id=args.doc_id if args.doc_id > 0 else None,
        base_url=args.url,
        page_workers=args.workers,
    )
    print(f"OCR Ollama [{args.entity or 'ALL'} model={args.model}]: {stats}")


if __name__ == "__main__":
    main()
