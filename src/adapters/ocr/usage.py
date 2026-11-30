"""Registro y cálculo de consumo de tokens y costo estimado para OCR con Gemini."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

# Tarifas aproximadas por 1 millón de tokens (USD: input, output).
MODEL_PRICING_PER_1M_USD: dict[str, tuple[float, float]] = {
    "gemini-3.5-flash-lite": (0.25, 1.50),
    "gemini-3.8-flash": (0.75, 3.75),
}
DEFAULT_PRICING_PER_1M_USD: tuple[float, float] = (0.25, 1.50)


@dataclass(frozen=True)
class PageUsage:
    """Consumo de tokens y costo estimado para una página procesada por Gemini."""

    prompt_tokens: int
    candidates_tokens: int
    thoughts_tokens: int
    total_tokens: int
    estimated_cost_usd: float


def _int_field(mapping: dict[str, object], key: str) -> int:
    raw = mapping.get(key, 0)
    if isinstance(raw, bool):
        return 0
    if isinstance(raw, (int, float)):
        return int(raw)
    if isinstance(raw, str) and raw.isdigit():
        return int(raw)
    return 0


def extract_usage_metadata(
    body: dict[str, object],
    model: str,
    is_batch: bool = False,
) -> PageUsage:
    """Extrae `usageMetadata` de una respuesta de Gemini y calcula el costo estimado."""
    raw_meta = body.get("usageMetadata")
    meta = raw_meta if isinstance(raw_meta, dict) else {}
    prompt_tokens = _int_field(meta, "promptTokenCount")
    candidates_tokens = _int_field(meta, "candidatesTokenCount")
    thoughts_tokens = _int_field(meta, "thoughtsTokenCount")
    total_tokens = _int_field(meta, "totalTokenCount") or (
        prompt_tokens + candidates_tokens + thoughts_tokens
    )

    in_rate, out_rate = MODEL_PRICING_PER_1M_USD.get(model, DEFAULT_PRICING_PER_1M_USD)
    output_tokens = candidates_tokens + thoughts_tokens
    cost = (prompt_tokens * in_rate + output_tokens * out_rate) / 1_000_000.0
    if is_batch:
        cost *= 0.5
    return PageUsage(
        prompt_tokens=prompt_tokens,
        candidates_tokens=candidates_tokens,
        thoughts_tokens=thoughts_tokens,
        total_tokens=total_tokens,
        estimated_cost_usd=round(cost, 8),
    )


def record_page_usage(
    conn: sqlite3.Connection,
    entity_id: str,
    document_id: int,
    page_number: int,
    model: str,
    usage: PageUsage,
) -> None:
    """Inserta una fila de consumo en `ocr_usage_log`."""
    conn.execute(
        """
        INSERT INTO ocr_usage_log (
            entity_id, document_id, page_number, model,
            prompt_tokens, candidates_tokens, thoughts_tokens,
            total_tokens, estimated_cost_usd, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            entity_id,
            document_id,
            page_number,
            model,
            usage.prompt_tokens,
            usage.candidates_tokens,
            usage.thoughts_tokens,
            usage.total_tokens,
            usage.estimated_cost_usd,
            datetime.now(UTC).isoformat(),
        ),
    )


def query_usage_summary(conn: sqlite3.Connection) -> dict[str, object]:
    """Resume el consumo acumulado total y desglosado por modelo."""
    totals = conn.execute(
        """
        SELECT
            COUNT(*) AS pages,
            COUNT(DISTINCT document_id) AS documents,
            COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
            COALESCE(SUM(candidates_tokens), 0) AS candidates_tokens,
            COALESCE(SUM(thoughts_tokens), 0) AS thoughts_tokens,
            COALESCE(SUM(total_tokens), 0) AS total_tokens,
            COALESCE(SUM(estimated_cost_usd), 0.0) AS estimated_cost_usd
        FROM ocr_usage_log
        """
    ).fetchone()

    by_model_rows = conn.execute(
        """
        SELECT
            model,
            COUNT(*) AS pages,
            COUNT(DISTINCT document_id) AS documents,
            COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
            COALESCE(SUM(candidates_tokens), 0) AS candidates_tokens,
            COALESCE(SUM(thoughts_tokens), 0) AS thoughts_tokens,
            COALESCE(SUM(total_tokens), 0) AS total_tokens,
            COALESCE(SUM(estimated_cost_usd), 0.0) AS estimated_cost_usd
        FROM ocr_usage_log
        GROUP BY model
        ORDER BY estimated_cost_usd DESC
        """
    ).fetchall()

    return {
        "pages": int(totals["pages"]),
        "documents": int(totals["documents"]),
        "prompt_tokens": int(totals["prompt_tokens"]),
        "candidates_tokens": int(totals["candidates_tokens"]),
        "thoughts_tokens": int(totals["thoughts_tokens"]),
        "total_tokens": int(totals["total_tokens"]),
        "estimated_cost_usd": round(float(totals["estimated_cost_usd"]), 6),
        "by_model": [
            {
                "model": str(r["model"]),
                "pages": int(r["pages"]),
                "documents": int(r["documents"]),
                "prompt_tokens": int(r["prompt_tokens"]),
                "candidates_tokens": int(r["candidates_tokens"]),
                "thoughts_tokens": int(r["thoughts_tokens"]),
                "total_tokens": int(r["total_tokens"]),
                "estimated_cost_usd": round(float(r["estimated_cost_usd"]), 6),
            }
            for r in by_model_rows
        ],
    }
