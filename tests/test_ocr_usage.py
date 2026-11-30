"""Pruebas unitarias para el registro de consumo de tokens y costo OCR."""

from __future__ import annotations

import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from src.adapters.ocr.usage import (
    extract_usage_metadata,
    query_usage_summary,
    record_page_usage,
)
from src.adapters.persistence.db import init_db, upsert_entity
from src.domain.models import PublicEntity


class OcrUsageTests(unittest.TestCase):
    """Valida extracción de `usageMetadata`, persistencia y resumen acumulado."""

    def test_extract_record_and_summarize_usage(self) -> None:
        body: dict[str, object] = {
            "usageMetadata": {
                "promptTokenCount": 2000,
                "candidatesTokenCount": 1000,
                "thoughtsTokenCount": 200,
                "totalTokenCount": 3200,
            }
        }
        usage = extract_usage_metadata(body, model="gemini-3.5-flash-lite")
        self.assertEqual(usage.prompt_tokens, 2000)
        self.assertEqual(usage.candidates_tokens, 1000)
        self.assertEqual(usage.thoughts_tokens, 200)
        self.assertEqual(usage.total_tokens, 3200)
        # (2000 * 0.25 + 1200 * 1.50) / 1_000_000 = 0.0023
        self.assertAlmostEqual(usage.estimated_cost_usd, 0.0023, places=6)

        with tempfile.TemporaryDirectory() as tmp:
            conn = init_db(Path(tmp) / "usage.db")
            entity = PublicEntity(
                entity_id="gt-muni-test",
                name="Municipalidad Test",
                country="GT",
                portal_url="https://test.laip.gt/",
                provider_id="joomla_dropfiles",
                provider_key="test",
                base_url="https://test.laip.gt/",
            )
            upsert_entity(conn, entity, datetime.now(UTC).isoformat())
            cur = conn.execute(
                """
                INSERT INTO documents (
                    entity_id, provider_id, numeral, year, month,
                    title_web, source_url, captured_at
                )
                VALUES (?, 'joomla_dropfiles', '03', 2026, 1,
                        'Dir', 'https://test.laip.gt/d.pdf', ?)
                """,
                (entity.entity_id, datetime.now(UTC).isoformat()),
            )
            assert cur.lastrowid is not None
            doc_id = int(cur.lastrowid)

            record_page_usage(conn, entity.entity_id, doc_id, 1, "gemini-3.5-flash-lite", usage)
            record_page_usage(conn, entity.entity_id, doc_id, 2, "gemini-3.5-flash-lite", usage)
            conn.commit()

            summary = query_usage_summary(conn)
            self.assertEqual(summary["pages"], 2)
            self.assertEqual(summary["documents"], 1)
            self.assertEqual(summary["total_tokens"], 6400)
            self.assertAlmostEqual(float(str(summary["estimated_cost_usd"])), 0.0046, places=6)
            conn.close()


if __name__ == "__main__":
    unittest.main()
