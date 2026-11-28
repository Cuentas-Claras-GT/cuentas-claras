"""Verificador y gatekeeper multimodal usando Gemini Decisions API (`gemini-decision-1`)."""

from __future__ import annotations

import argparse
import base64
import io
import os
import sqlite3
import time
from pathlib import Path

import pypdfium2 as pdfium
import requests

from src.adapters.persistence.db import init_db
from src.domain.settings import DB_PATH

DECISIONS_URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
DEFAULT_DECISION_MODEL = "gemini-decision-1"
RETRY_BACKOFF_SECONDS = (5, 15, 30)
VERIFIED_THRESHOLD = 0.70
SUSPECTED_OCR_THRESHOLD = 0.35


def _render_single_page_png(pdf_path: Path, page_number: int, dpi: int = 200) -> bytes:
    """Renderiza una página específica (1-based) del PDF a PNG."""
    pdf = pdfium.PdfDocument(pdf_path)
    try:
        idx = max(0, min(page_number - 1, len(pdf) - 1))
        bitmap = pdf[idx].render(scale=dpi / 72.0)
        pil_img = bitmap.to_pil()
        buf = io.BytesIO()
        pil_img.save(buf, format="PNG")
        return buf.getvalue()
    finally:
        pdf.close()


def call_gemini_decisions(
    png_bytes: bytes,
    questions: dict[str, dict[str, object]],
    api_key: str,
    model: str = DEFAULT_DECISION_MODEL,
) -> tuple[dict[str, dict[str, object]], int]:
    """Evalúa un lote de preguntas tipadas sobre una imagen con 0 tokens de salida."""
    b64 = base64.b64encode(png_bytes).decode("ascii")
    payload: dict[str, object] = {
        "model": model,
        "input": [{"type": "image", "data": b64, "mime_type": "image/png"}],
        "questions": questions,
    }
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}

    resp: requests.Response | None = None
    for attempt in range(len(RETRY_BACKOFF_SECONDS) + 1):
        resp = requests.post(DECISIONS_URL, headers=headers, json=payload, timeout=90)
        if resp.status_code not in {429, 503} or attempt == len(RETRY_BACKOFF_SECONDS):
            break
        time.sleep(RETRY_BACKOFF_SECONDS[attempt])

    assert resp is not None
    if not resp.ok:
        msg = f"Decisions API HTTP {resp.status_code}: {resp.text[:300]}"
        raise RuntimeError(msg)

    body = resp.json()
    if not isinstance(body, dict):
        msg = "Respuesta inesperada de Decisions API"
        raise ValueError(msg)

    answers_raw = body.get("answers")
    answers: dict[str, dict[str, object]] = {}
    if isinstance(answers_raw, dict):
        for key, val in answers_raw.items():
            if isinstance(val, dict):
                answers[str(key)] = val

    usage = body.get("usage")
    out_tokens = 0
    if isinstance(usage, dict):
        raw_out = usage.get("total_output_tokens", 0)
        out_tokens = int(raw_out) if isinstance(raw_out, (int, float)) else 0
    return (answers, out_tokens)


def _extract_noul(answer: dict[str, object]) -> float | None:
    raw = answer.get("noul")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw)
    return None


def gatekeep_page_image(
    png_bytes: bytes,
    expected_numeral: str,
    api_key: str,
) -> tuple[bool, float, str]:
    """Capa 0: verifica en una llamada si la página 1 pertenece al numeral esperado."""
    expected_desc = (
        "Numeral 03: Directorio de empleados y servidores públicos (nombres, cargos, teléfonos)"
        if expected_numeral == "03"
        else "Numeral 04: Remuneraciones, planilla de sueldos o dietas del Concejo Municipal"
    )
    questions: dict[str, dict[str, object]] = {
        "matches_expected": {
            "type": "noul",
            "instructions": f"Does this document belong to {expected_desc}?",
        },
        "doc_type": {
            "type": "choice",
            "instructions": "Classify what type of municipal LAIP document this image shows.",
            "criteria": {
                "directorio": "Employee directory with names, roles, offices, phones or emails.",
                "planilla": "Payroll table with salaries, bonuses, deductions or net pay.",
                "dietas": "Municipal council per-diem/dietas table.",
                "contrato_o_licitacion": "Lease contract, procurement, tender or legal contract.",
                "otro": "Any other document type.",
            },
        },
    }
    answers, _ = call_gemini_decisions(png_bytes, questions, api_key=api_key)
    match_ans = answers.get("matches_expected", {})
    prob = _extract_noul(match_ans) or 0.0
    probs_raw = answers.get("doc_type", {}).get("probabilities")
    best_type = "otro"
    if isinstance(probs_raw, dict) and probs_raw:
        best_type = max(
            (str(k) for k in probs_raw),
            key=lambda k: float(probs_raw[k]) if isinstance(probs_raw[k], (int, float)) else 0.0,
        )
    return (prob >= 0.5, round(prob, 4), best_type)


def _build_finding_questions(row: sqlite3.Row) -> dict[str, dict[str, object]]:
    """Genera preguntas `noul` atómicas para validar los valores impresos de una fila."""
    fid = int(row["finding_id"])
    name = str(row["raw_name"] or "")
    row_no = int(row["row_number"] or 0)
    prefix = f"En la fila No. {row_no} ({name}) de la tabla,"

    questions: dict[str, dict[str, object]] = {}
    base_val = float(row["base_salary_gtq"] or 0.0)
    dietas_val = float(row["dietas_gtq"] or 0.0)
    total_val = float(row["total_income_gtq"] or 0.0)
    net_val = float(row["net_pay_gtq"] or 0.0)

    if dietas_val > 0.0:
        questions[f"f{fid}_dietas"] = {
            "type": "noul",
            "instructions": (
                f"{prefix} ¿la columna DIETAS muestra literalmente Q {dietas_val:,.2f} "
                f"(o {dietas_val:,.2f})?"
            ),
        }
    if base_val > 0.0:
        questions[f"f{fid}_base"] = {
            "type": "noul",
            "instructions": (
                f"{prefix} ¿la columna SUELDO BASE muestra literalmente Q {base_val:,.2f} "
                f"(o {base_val:,.2f})?"
            ),
        }
    questions[f"f{fid}_total"] = {
        "type": "noul",
        "instructions": (
            f"{prefix} ¿la columna TOTAL INGRESO muestra literalmente Q {total_val:,.2f} "
            f"(o {total_val:,.2f})?"
        ),
    }
    if net_val > 0.0:
        questions[f"f{fid}_net"] = {
            "type": "noul",
            "instructions": (
                f"{prefix} ¿la columna LIQUIDO muestra literalmente Q {net_val:,.2f} "
                f"(o {net_val:,.2f})?"
            ),
        }
    return questions


def _classify_score(score: float) -> str:
    if score >= VERIFIED_THRESHOLD:
        return "verified_official_error"
    if score <= SUSPECTED_OCR_THRESHOLD:
        return "suspected_ocr_error"
    return "needs_human_review"


def verify_audit_findings(
    entity_id: str,
    doc_id: int | None = None,
    limit_pages: int | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, int]:
    """Verifica hallazgos de `audit_findings` por página usando `gemini-decision-1`."""
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        msg = "Falta GEMINI_API_KEY o GOOGLE_API_KEY en el entorno"
        raise RuntimeError(msg)

    conn = init_db(db_path)
    where = [
        "af.entity_id = ?",
        "af.entry_id IS NOT NULL",
        "af.verification_status = 'unverified'",
    ]
    params: list[object] = [entity_id]
    if doc_id is not None:
        where.append("af.document_id = ?")
        params.append(doc_id)

    rows = conn.execute(
        f"""
        SELECT
            af.id AS finding_id,
            af.document_id,
            af.page_number,
            af.row_number,
            d.local_path,
            re.raw_name,
            re.dietas_gtq,
            re.base_salary_gtq,
            re.total_income_gtq,
            re.net_pay_gtq
        FROM audit_findings af
        JOIN documents d ON d.id = af.document_id
        JOIN remuneration_entries re ON re.id = af.entry_id
        WHERE {" AND ".join(where)}
        ORDER BY af.document_id ASC, af.page_number ASC, af.id ASC
        """,
        params,
    ).fetchall()

    by_page: dict[tuple[int, int], list[sqlite3.Row]] = {}
    for row in rows:
        key = (int(row["document_id"]), int(row["page_number"] or 1))
        by_page.setdefault(key, []).append(row)

    pages = list(by_page.items())
    if limit_pages is not None and limit_pages > 0:
        pages = pages[:limit_pages]

    stats = {
        "pages_checked": 0,
        "findings_checked": 0,
        "verified_official_error": 0,
        "suspected_ocr_error": 0,
        "needs_human_review": 0,
        "output_tokens": 0,
    }

    for (_cur_doc_id, page_num), page_findings in pages:
        pdf_path = Path(str(page_findings[0]["local_path"] or ""))
        if not pdf_path.exists():
            continue

        png_bytes = _render_single_page_png(pdf_path, page_num)
        questions: dict[str, dict[str, object]] = {}
        finding_qkeys: dict[int, list[str]] = {}
        for f_row in page_findings:
            fid = int(f_row["finding_id"])
            f_questions = _build_finding_questions(f_row)
            finding_qkeys[fid] = list(f_questions.keys())
            questions.update(f_questions)

        if not questions:
            continue

        answers, out_tokens = call_gemini_decisions(png_bytes, questions, api_key=api_key)
        stats["pages_checked"] += 1
        stats["output_tokens"] += out_tokens

        for fid, qkeys in finding_qkeys.items():
            probs: list[float] = []
            for qk in qkeys:
                if qk in answers:
                    val = _extract_noul(answers[qk])
                    if val is not None:
                        probs.append(val)
            if not probs:
                continue
            score = round(min(probs), 4)
            status = _classify_score(score)
            conn.execute(
                """
                UPDATE audit_findings
                SET verification_status = ?, verification_score = ?
                WHERE id = ?
                """,
                (status, score, fid),
            )
            stats["findings_checked"] += 1
            stats[status] += 1

    conn.commit()
    conn.close()
    return stats


def parse_args() -> argparse.Namespace:
    """Procesa argumentos CLI del verificador `gemini-decision-1`."""
    parser = argparse.ArgumentParser(description="Verificador OCR con Gemini Decisions API")
    parser.add_argument("--entity", default="gt-muni-cajola", help="ID de la entidad")
    parser.add_argument("--doc-id", type=int, default=0, help="ID específico de documento")
    parser.add_argument("--limit-pages", type=int, default=0, help="Máximo de páginas a verificar")
    return parser.parse_args()


def main() -> None:
    """Punto de entrada CLI."""
    args = parse_args()
    stats = verify_audit_findings(
        entity_id=args.entity,
        doc_id=args.doc_id if args.doc_id > 0 else None,
        limit_pages=args.limit_pages if args.limit_pages > 0 else None,
    )
    print(f"Verificación Gemini Decision [{args.entity}]: {stats}")


if __name__ == "__main__":
    main()
