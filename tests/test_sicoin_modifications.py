"""Pruebas unitarias para el parser de modificaciones presupuestarias SICOIN GL."""

from __future__ import annotations

import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from src.adapters.parsers.sicoin_modifications import (
    detect_modification_header,
    parse_modification_pages,
    persist_modification_document,
)
from src.adapters.persistence.db import init_db, upsert_entity
from src.domain.models import PublicEntity

SAMPLE_R00816414 = "\n".join(
    [
        "  SIAF: SICOIN GL                                    Pagina: Página 1 de 1",
        "  MUNICIPALIDAD DE ZAPOTITLAN                        Fecha:  15/05/2019",
        "  CLASIFICACIÓN INSTITUCIONAL: 12102210              R00816414.rpt",
        "           Detalle de transferencias presupuestarias",
        "            Periodo del: 01/04/2019 al 30/04/2019",
        " Estructura Programatica    Descripción Cuenta        Debito        Credito",
        "No. Expediente: 339   Fecha de aprobación: 15/04/2019  Documento de respaldo: 017-3-12",
        "  13 02 001 024 000 173 22-0101-0001 00   MANTENIMIENTO DE BIENES DE USO COMÚN",
        "                                                     242,072.00           0.00",
        "  17 01 001 000 001 331 22-0101-0001 00   CONSTRUCCIONES        0.00  242,072.00",
        "                                          Totales:   242,072.00  242,072.00",
    ]
)

SAMPLE_R00816290 = "\n".join(
    [
        "  SIAF: SICOIN GL                                    Pagina: Página 1 de 2",
        "  MUNICIPALIDAD DE TUCURU                            Fecha:  07/11/2022",
        "  CLASIFICACIÓN INSTITUCIONAL: 12101606              R00816290.rpt",
        "        Detalle de ampliaciones y disminuciones presupuestarias",
        "            Periodo del: 01/10/2022 al 31/10/2022",
        "Estructura Programatica     Descripción Cuenta        Debito        Credito",
        "No. Expediente: 207",
        "  Fecha de aprobación: 05/10/2022  Documento de respaldo 57-2022",
        " INGRESOS",
        " 16.02.10.05.00.21-0101-0001  IVA-PAZ para             0.00     250,000.00",
        "                              Funcionamiento",
        " EGRESOS",
        " 23 00 001 001 000 262 29-0101-0002 00  COMBUSTIBLES   0.00     100,000.00",
    ]
)


class SicoinModificationsTests(unittest.TestCase):
    """Valida detección y extracción de reportes R00816414.rpt y R00816290.rpt."""

    def test_detect_and_parse_transferencias_r00816414(self) -> None:
        header = detect_modification_header(SAMPLE_R00816414, fallback_year=2019)
        assert header is not None
        self.assertEqual(header.modification_type, "transferencia")
        self.assertEqual(header.period, "2019-04")

        rows = parse_modification_pages([SAMPLE_R00816414])
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].expediente_no, "339")
        self.assertEqual(rows[0].approval_date, "15/04/2019")
        self.assertEqual(rows[0].backing_document, "017-3-12")
        self.assertEqual(rows[0].renglon, "173")
        self.assertAlmostEqual(rows[0].debit_gtq, 242072.0)
        self.assertAlmostEqual(rows[0].credit_gtq, 0.0)
        self.assertAlmostEqual(rows[1].credit_gtq, 242072.0)

    def test_detect_and_persist_ampliaciones_r00816290(self) -> None:
        header = detect_modification_header(SAMPLE_R00816290, fallback_year=2022)
        assert header is not None
        self.assertEqual(header.modification_type, "ampliacion_disminucion")
        self.assertEqual(header.period, "2022-10")

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "mods.db"
            conn = init_db(db_path)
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
                VALUES (?, 'joomla_dropfiles', '07', 2022, 10,
                        'Ampliaciones', 'https://test.laip.gt/a.pdf', ?)
                """,
                (entity.entity_id, datetime.now(UTC).isoformat()),
            )
            assert cur.lastrowid is not None
            doc_id = int(cur.lastrowid)

            status, count = persist_modification_document(
                conn, doc_id, entity.entity_id, [SAMPLE_R00816290], header
            )
            conn.commit()
            self.assertEqual(status, "parsed")
            self.assertEqual(count, 2)

            saved = conn.execute(
                "SELECT program_code, renglon, description, credit_gtq "
                "FROM budget_modification_entries WHERE document_id = ? ORDER BY entry_index",
                (doc_id,),
            ).fetchall()
            self.assertEqual(len(saved), 2)
            self.assertEqual(saved[0]["program_code"], "ING")
            self.assertIn("Funcionamiento", saved[0]["description"])
            self.assertAlmostEqual(float(saved[0]["credit_gtq"]), 250000.0)
            self.assertEqual(saved[1]["renglon"], "262")
            conn.close()


if __name__ == "__main__":
    unittest.main()
