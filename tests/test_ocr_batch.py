"""Pruebas unitarias para el procesamiento OCR asíncrono con Gemini Batch API."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from src.adapters.ocr.batch import ingest_batch_jsonl
from src.adapters.ocr.usage import query_usage_summary
from src.adapters.persistence.db import init_db, upsert_entity
from src.domain.models import PublicEntity


class OcrBatchTests(unittest.TestCase):
    """Valida ingesta de respuestas JSONL Batch y registro con 50% de descuento."""

    def test_ingest_batch_jsonl_updates_directory_and_usage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            conn = init_db(Path(tmp) / "batch.db")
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
                    title_web, source_url, captured_at, parse_status
                )
                VALUES (?, 'joomla_dropfiles', '03', 2026, 2,
                        'Dir Febrero 2026', 'https://test.laip.gt/f.pdf', ?, 'needs_ocr')
                """,
                (entity.entity_id, datetime.now(UTC).isoformat()),
            )
            assert cur.lastrowid is not None
            doc_id = int(cur.lastrowid)

            page_payload = {
                "is_expected_numeral": True,
                "detected_document_type": "directorio",
                "period_inside_pdf": "2026-02",
                "updated_inside_pdf": "2026-02-28",
                "rows": [
                    {
                        "row_number": 1,
                        "raw_name": "ANA MARIA LOPEZ PEREZ",
                        "raw_role": "SECRETARIA MUNICIPAL",
                        "raw_org_unit": "SECRETARIA",
                        "office_address": "PALACIO MUNICIPAL",
                        "phone": "7777-0000",
                        "extension": "101",
                        "mobile": "",
                        "email": "sec@muni.gob.gt",
                    }
                ],
            }
            line_obj = {
                "key": f"{doc_id}:1",
                "response": {
                    "candidates": [{"content": {"parts": [{"text": json.dumps(page_payload)}]}}],
                    "usageMetadata": {
                        "promptTokenCount": 2000,
                        "candidatesTokenCount": 1000,
                        "thoughtsTokenCount": 200,
                        "totalTokenCount": 3200,
                    },
                },
            }

            summary = ingest_batch_jsonl(
                conn, json.dumps(line_obj) + "\n", model="gemini-3.5-flash-lite"
            )
            conn.commit()

            self.assertEqual(summary["docs"], 1)
            self.assertEqual(summary["parsed"], 1)
            self.assertEqual(summary["rows"], 1)
            # 50% de 0.0023 = 0.00115
            self.assertAlmostEqual(float(summary["estimated_cost_usd"]), 0.00115, places=6)

            doc_row = conn.execute(
                "SELECT parse_status, extraction_method, row_count FROM documents WHERE id = ?",
                (doc_id,),
            ).fetchone()
            self.assertEqual(doc_row["parse_status"], "parsed")
            self.assertEqual(doc_row["extraction_method"], "gemini-batch:gemini-3.5-flash-lite")
            self.assertEqual(doc_row["row_count"], 1)

            dir_count = conn.execute(
                "SELECT COUNT(*) FROM directory_entries WHERE document_id = ?", (doc_id,)
            ).fetchone()[0]
            self.assertEqual(dir_count, 1)

            usage = query_usage_summary(conn)
            self.assertAlmostEqual(float(str(usage["estimated_cost_usd"])), 0.00115, places=6)
            conn.close()


if __name__ == "__main__":
    unittest.main()
