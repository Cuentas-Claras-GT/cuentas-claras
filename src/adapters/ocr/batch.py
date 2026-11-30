"""Procesamiento OCR asíncrono en lote con Gemini Batch API (50% de descuento)."""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import requests

from src.adapters.ocr.gemini import (
    DEFAULT_MODEL,
    _as_str,
    _resolve_period,
    _save_numeral_03_rows,
    _save_numeral_04_rows,
    render_pdf_pages_png,
)
from src.adapters.ocr.prompts import PROMPT_03_PAGE, PROMPT_04_PAGE
from src.adapters.ocr.usage import extract_usage_metadata, record_page_usage
from src.adapters.persistence.db import init_db, refresh_people_periods
from src.domain.normalize import normalize_text
from src.domain.settings import DB_PATH, load_dotenv_if_present

API_ROOT = "https://generativelanguage.googleapis.com"


def _require_api_key() -> str:
    load_dotenv_if_present()
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        msg = "Falta GEMINI_API_KEY o GOOGLE_API_KEY en el entorno"
        raise RuntimeError(msg)
    return api_key


def _extract_candidate_json(body: dict[str, object]) -> dict[str, object] | None:
    candidates = body.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return None
    first = candidates[0]
    content = first.get("content") if isinstance(first, dict) else None
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list) or not parts:
        return None
    raw_text = _as_str(parts[0].get("text") if isinstance(parts[0], dict) else "")
    if raw_text.startswith("```"):
        raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.DOTALL)
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def build_batch_jsonl(docs: list[sqlite3.Row], out_path: Path) -> int:
    """Genera un archivo JSONL con todas las páginas JPEG de `docs` para Batch API."""
    total_requests = 0
    with out_path.open("w", encoding="utf-8") as handle:
        for doc in docs:
            local_path = Path(str(doc["local_path"] or ""))
            if not local_path.exists():
                continue
            doc_id = int(doc["id"])
            numeral = str(doc["numeral"])
            template = PROMPT_03_PAGE if numeral == "03" else PROMPT_04_PAGE
            images = render_pdf_pages_png(local_path)
            for page_num, img_bytes in enumerate(images, start=1):
                entry = {
                    "key": f"{doc_id}:{page_num}",
                    "request": {
                        "contents": [
                            {
                                "parts": [
                                    {
                                        "inline_data": {
                                            "mime_type": "image/jpeg",
                                            "data": base64.b64encode(img_bytes).decode("ascii"),
                                        }
                                    },
                                    {"text": template.format(page_number=page_num)},
                                ]
                            }
                        ],
                        "generationConfig": {
                            "temperature": 0,
                            "responseMimeType": "application/json",
                            "maxOutputTokens": 32768,
                            "thinkingConfig": {"thinkingLevel": "low"},
                        },
                    },
                }
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
                total_requests += 1
    return total_requests


def upload_jsonl_file(file_path: Path, display_name: str, api_key: str) -> str:
    """Sube el archivo JSONL mediante resumable upload a Gemini Files API."""
    data = file_path.read_bytes()
    start_headers = {
        "x-goog-api-key": api_key,
        "X-Goog-Upload-Protocol": "resumable",
        "X-Goog-Upload-Command": "start",
        "X-Goog-Upload-Header-Content-Length": str(len(data)),
        "X-Goog-Upload-Header-Content-Type": "application/jsonl",
        "Content-Type": "application/json",
    }
    start_resp = requests.post(
        f"{API_ROOT}/upload/v1beta/files",
        headers=start_headers,
        json={"file": {"display_name": display_name}},
        timeout=60,
    )
    start_resp.raise_for_status()
    upload_url = start_resp.headers.get("X-Goog-Upload-URL")
    if not upload_url:
        msg = "Files API no devolvió X-Goog-Upload-URL"
        raise RuntimeError(msg)

    fin_resp = requests.post(
        upload_url,
        headers={
            "Content-Length": str(len(data)),
            "X-Goog-Upload-Offset": "0",
            "X-Goog-Upload-Command": "upload, finalize",
        },
        data=data,
        timeout=300,
    )
    fin_resp.raise_for_status()
    info = fin_resp.json()
    file_obj = info.get("file") if isinstance(info, dict) else None
    if not isinstance(file_obj, dict) or not file_obj.get("name"):
        msg = f"Respuesta inesperada al subir archivo: {info}"
        raise RuntimeError(msg)
    return str(file_obj["name"])


def create_batch_job(
    file_name: str,
    model: str,
    display_name: str,
    api_key: str,
) -> dict[str, object]:
    """Crea un Batch Job en Gemini `batchGenerateContent`."""
    resp = requests.post(
        f"{API_ROOT}/v1beta/models/{model}:batchGenerateContent",
        headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
        json={"batch": {"display_name": display_name, "input_config": {"file_name": file_name}}},
        timeout=60,
    )
    if not resp.ok:
        msg = f"Gemini Batch HTTP {resp.status_code}: {resp.text[:400]}"
        raise RuntimeError(msg)
    body = resp.json()
    if not isinstance(body, dict):
        msg = "Respuesta Batch inesperada"
        raise RuntimeError(msg)
    return body


def get_batch_job(job_name: str, api_key: str) -> dict[str, object]:
    """Consulta el estado actual de un Batch Job."""
    resp = requests.get(
        f"{API_ROOT}/v1beta/{job_name}",
        headers={"x-goog-api-key": api_key},
        timeout=30,
    )
    resp.raise_for_status()
    body = resp.json()
    return body if isinstance(body, dict) else {}


def download_batch_output(responses_file: str, api_key: str) -> str:
    """Descarga el contenido JSONL de respuestas de un Batch Job completado."""
    resp = requests.get(
        f"{API_ROOT}/download/v1beta/{responses_file}:download?alt=media",
        headers={"x-goog-api-key": api_key},
        timeout=180,
    )
    resp.raise_for_status()
    return resp.text


def _resolve_responses_file(job: dict[str, object]) -> str | None:
    resp_obj = job.get("response")
    if isinstance(resp_obj, dict) and resp_obj.get("responsesFile"):
        return str(resp_obj["responsesFile"])
    meta = job.get("metadata")
    if isinstance(meta, dict):
        out = meta.get("output")
        if isinstance(out, dict) and out.get("responsesFile"):
            return str(out["responsesFile"])
    return None


def ingest_batch_jsonl(
    conn: sqlite3.Connection,
    jsonl_text: str,
    model: str,
) -> dict[str, int | float]:
    """Procesa el JSONL devuelto por Gemini Batch, guarda filas y registra costo Batch."""
    by_doc: dict[int, list[tuple[int, dict[str, object]]]] = {}
    errors = 0
    for raw_line in jsonl_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        item = json.loads(line)
        if not isinstance(item, dict) or "key" not in item:
            continue
        key_parts = str(item["key"]).split(":", 1)
        if len(key_parts) != 2 or not key_parts[0].isdigit() or not key_parts[1].isdigit():
            continue
        doc_id, page_num = int(key_parts[0]), int(key_parts[1])
        resp_body = item.get("response")
        if isinstance(resp_body, dict):
            by_doc.setdefault(doc_id, []).append((page_num, resp_body))
        else:
            errors += 1

    stats: dict[str, int | float] = {
        "docs": 0,
        "parsed": 0,
        "wrong_document": 0,
        "errors": errors,
        "rows": 0,
        "total_tokens": 0,
        "estimated_cost_usd": 0.0,
    }
    touched_entities: set[str] = set()
    method = f"gemini-batch:{model}"

    for doc_id, page_entries in by_doc.items():
        doc = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if doc is None:
            continue
        entity_id = str(doc["entity_id"])
        numeral = str(doc["numeral"])
        doc_year = int(doc["year"])
        doc_month = int(doc["month"]) if doc["month"] is not None else None
        title_web = str(doc["title_web"])
        rec_type = "dietas" if "DIETA" in normalize_text(title_web) else "planilla"
        touched_entities.add(entity_id)
        stats["docs"] = int(stats["docs"]) + 1

        collected: list[tuple[int, dict[str, object]]] = []
        period_raw: object = None
        updated_val: str | None = None
        detected_type = ""
        any_expected = False

        for page_num, resp_body in sorted(page_entries, key=lambda x: x[0]):
            usage = extract_usage_metadata(resp_body, model=model, is_batch=True)
            record_page_usage(conn, entity_id, doc_id, page_num, model, usage)
            stats["total_tokens"] = int(stats["total_tokens"]) + usage.total_tokens
            stats["estimated_cost_usd"] = round(
                float(stats["estimated_cost_usd"]) + usage.estimated_cost_usd, 6
            )
            parsed = _extract_candidate_json(resp_body)
            if parsed is None:
                stats["errors"] = int(stats["errors"]) + 1
                continue
            if period_raw is None and parsed.get("period_inside_pdf"):
                period_raw = parsed.get("period_inside_pdf")
            if updated_val is None and parsed.get("updated_inside_pdf"):
                updated_val = _as_str(parsed.get("updated_inside_pdf")) or None
            if not detected_type:
                detected_type = _as_str(parsed.get("detected_document_type"))
            if bool(parsed.get("is_expected_numeral", True)):
                any_expected = True
            raw_rows = parsed.get("rows")
            if isinstance(raw_rows, list):
                for row_obj in raw_rows:
                    if isinstance(row_obj, dict):
                        collected.append((page_num, row_obj))

        period_val = _resolve_period(period_raw, title_web, doc_year, doc_month)
        if not any_expected and not collected:
            conn.execute(
                "UPDATE documents SET period_inside_pdf = ?, updated_inside_pdf = ?, "
                "extraction_method = ?, parse_status = 'wrong_document', row_count = 0, "
                "notes = ? WHERE id = ?",
                (period_val, updated_val, method, f"Fuera de numeral: {detected_type}", doc_id),
            )
            stats["wrong_document"] = int(stats["wrong_document"]) + 1
            continue

        if numeral == "03":
            row_count = _save_numeral_03_rows(
                conn, entity_id, doc_id, doc_year, doc_month, period_val, collected
            )
        else:
            row_count = _save_numeral_04_rows(
                conn, entity_id, doc_id, doc_year, doc_month, period_val, rec_type, collected
            )
        conn.execute(
            "UPDATE documents SET period_inside_pdf = ?, updated_inside_pdf = ?, "
            "extraction_method = ?, parse_status = 'parsed', row_count = ?, notes = NULL "
            "WHERE id = ?",
            (period_val, updated_val, method, row_count, doc_id),
        )
        stats["parsed"] = int(stats["parsed"]) + 1
        stats["rows"] = int(stats["rows"]) + row_count

    for eid in touched_entities:
        refresh_people_periods(conn, eid)
    return stats


def _query_pending_docs(
    conn: sqlite3.Connection,
    entity_id: str,
    numeral: str,
    years: set[int] | None,
    limit: int | None,
    offset: int = 0,
) -> list[sqlite3.Row]:
    clauses = ["parse_status = 'needs_ocr'", "local_path IS NOT NULL"]
    params: list[object] = []
    if entity_id:
        clauses.append("entity_id = ?")
        params.append(entity_id)
    if numeral:
        clauses.append("numeral = ?")
        params.append(numeral)
    else:
        clauses.append("numeral IN ('03', '04')")
    if years:
        placeholders = ",".join("?" for _ in years)
        clauses.append(f"year IN ({placeholders})")
        params.extend(sorted(years))
    limit_sql = f"LIMIT {int(limit)}" if limit and limit > 0 else ("LIMIT -1" if offset > 0 else "")
    offset_sql = f"OFFSET {int(offset)}" if offset > 0 else ""
    return conn.execute(
        f"SELECT * FROM documents WHERE {' AND '.join(clauses)} "
        f"ORDER BY year DESC, month DESC, id ASC {limit_sql} {offset_sql}",
        params,
    ).fetchall()


def main() -> None:
    """Punto de entrada CLI para Gemini Batch OCR (`submit`, `status`, `collect`)."""
    parser = argparse.ArgumentParser(description="OCR en lote con Gemini Batch API (50% dto.)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_sub = sub.add_parser("submit", help="Sube JSONL y crea un Batch Job")
    p_sub.add_argument("--entity", default="", help="Filtrar por entity_id (vacío = todas)")
    p_sub.add_argument("--numeral", default="", help="Numeral opcional (03 o 04)")
    p_sub.add_argument("--years", default="", help="Años separados por coma (ej. 2025,2026)")
    p_sub.add_argument("--limit", type=int, default=10, help="Máximo de PDFs (default: 10)")
    p_sub.add_argument("--offset", type=int, default=0, help="Desplazamiento inicial (default: 0)")
    p_sub.add_argument("--model", default=DEFAULT_MODEL, help="Modelo Gemini")

    p_st = sub.add_parser("status", help="Consulta el estado de un Batch Job")
    p_st.add_argument("--job", required=True, help="Nombre del job (ej. batches/...)")

    p_col = sub.add_parser("collect", help="Descarga resultados e inserta en SQLite")
    p_col.add_argument("--job", required=True, help="Nombre del job (ej. batches/...)")
    p_col.add_argument("--model", default=DEFAULT_MODEL, help="Modelo Gemini usado")

    args = parser.parse_args()
    api_key = _require_api_key()

    if args.cmd == "submit":
        conn = init_db(DB_PATH)
        years = {int(y.strip()) for y in args.years.split(",") if y.strip()} or None
        docs = _query_pending_docs(conn, args.entity, args.numeral, years, args.limit, args.offset)
        conn.close()
        if not docs:
            print("No hay documentos pendientes de OCR con esos filtros.")
            return
        with tempfile.TemporaryDirectory() as tmp:
            jsonl_path = Path(tmp) / "batch_ocr.jsonl"
            pages_count = build_batch_jsonl(docs, jsonl_path)
            stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
            display = f"laip-ocr-{stamp}"
            uploaded_name = upload_jsonl_file(jsonl_path, display, api_key)
            job = create_batch_job(uploaded_name, args.model, display, api_key)
            print(
                f"Batch creado: job={job.get('name')} | docs={len(docs)} | "
                f"paginas={pages_count} | state={job.get('state')}"
            )
    elif args.cmd == "status":
        job = get_batch_job(args.job, api_key)
        raw_meta = job.get("metadata")
        meta = raw_meta if isinstance(raw_meta, dict) else {}
        print(
            f"job={job.get('name')} | state={meta.get('state') or job.get('state')} | "
            f"responsesFile={_resolve_responses_file(job)}"
        )
    elif args.cmd == "collect":
        job = get_batch_job(args.job, api_key)
        responses_file = _resolve_responses_file(job)
        if not responses_file:
            print(f"El job aún no tiene responsesFile disponible: {job}")
            return
        jsonl_text = download_batch_output(responses_file, api_key)
        conn = init_db(DB_PATH)
        summary = ingest_batch_jsonl(conn, jsonl_text, model=args.model)
        conn.commit()
        conn.close()
        print(f"Batch recolectado [{args.job}]: {summary}")


if __name__ == "__main__":
    main()
