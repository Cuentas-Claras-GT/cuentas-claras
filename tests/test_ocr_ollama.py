"""Pruebas unitarias para el adaptador OCR local con Ollama."""

from __future__ import annotations

import unittest

from src.adapters.ocr.ollama import _parse_ollama_json_content


class OcrOllamaTests(unittest.TestCase):
    """Valida el parseo de respuestas JSON devueltas por Ollama."""

    def test_parse_plain_and_fenced_json(self) -> None:
        plain = '{"is_expected_numeral": true, "rows": [{"raw_name": "JUAN PEREZ"}]}'
        parsed_plain = _parse_ollama_json_content(plain)
        self.assertTrue(parsed_plain["is_expected_numeral"])

        fenced = '```json\n{"is_expected_numeral": false, "rows": []}\n```'
        parsed_fenced = _parse_ollama_json_content(fenced)
        self.assertFalse(parsed_fenced["is_expected_numeral"])


if __name__ == "__main__":
    unittest.main()
