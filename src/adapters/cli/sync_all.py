"""Orquestador multi-entidad para ingesta, parsing, reconciliación y auditoría."""

from __future__ import annotations

import argparse
from pathlib import Path

import requests

from src.adapters.cli.crawler import crawl_entity_numeral
from src.adapters.parsers.numeral_03 import parse_pending_documents as parse_numeral_03
from src.adapters.parsers.numeral_04 import parse_pending_documents as parse_numeral_04
from src.adapters.parsers.numeral_07 import parse_pending_documents as parse_numeral_07
from src.adapters.parsers.numeral_08 import parse_pending_documents as parse_numeral_08
from src.adapters.persistence.db import (
    init_db,
    list_entity_configs,
    load_entity_config,
    reconcile_people,
)
from src.application.audit import run_audit
from src.domain.settings import DB_PATH, EntityConfig


def sync_entity(
    entity: EntityConfig,
    target_years: set[int] | None,
    limit: int | None,
    db_path: Path = DB_PATH,
) -> dict[str, object]:
    """Ejecuta crawl, parsing (03, 04, 07 y 08), reconciliación y auditoría para una entidad."""
    crawl_stats: dict[str, object] = {}
    for numeral in ("03", "04", "07", "08"):
        try:
            crawl_stats[numeral] = crawl_entity_numeral(
                entity=entity,
                numeral=numeral,
                target_years=target_years,
                limit=limit,
                db_path=db_path,
            )
        except requests.RequestException as exc:
            crawl_stats[numeral] = {"error": str(exc)}

    parse_03 = parse_numeral_03(entity_id=entity.entity_id, db_path=db_path)
    parse_04 = parse_numeral_04(entity_id=entity.entity_id, db_path=db_path)
    parse_07 = parse_numeral_07(entity_id=entity.entity_id, db_path=db_path)
    parse_08 = parse_numeral_08(entity_id=entity.entity_id, db_path=db_path)

    total_parsed = sum(
        int(stats.get("parsed", 0)) for stats in (parse_03, parse_04, parse_07, parse_08)
    )
    if total_parsed > 0:
        conn = init_db(db_path)
        reconcile: dict[str, int] = reconcile_people(conn, entity.entity_id)
        conn.close()
        audit: dict[str, int] = run_audit(entity_id=entity.entity_id, db_path=db_path)
    else:
        reconcile = {"skipped": 1}
        audit = {"skipped": 1}
    return {
        "entity_id": entity.entity_id,
        "crawl": crawl_stats,
        "parse_03": parse_03,
        "parse_04": parse_04,
        "parse_07": parse_07,
        "parse_08": parse_08,
        "reconcile": reconcile,
        "audit": audit,
    }


def parse_args() -> argparse.Namespace:
    """Procesa argumentos CLI de `sync_all`."""
    parser = argparse.ArgumentParser(description="Sincroniza todas las entidades registradas")
    parser.add_argument(
        "--entities",
        default="",
        help="IDs de entidad separados por coma. Vacío = todas.",
    )
    parser.add_argument(
        "--years",
        default="",
        help="Años separados por coma (ej. 2026). Vacío = todos.",
    )
    parser.add_argument("--limit", type=int, default=0, help="Máximo de PDFs por numeral")
    return parser.parse_args()


def main() -> None:
    """Punto de entrada CLI."""
    args = parse_args()
    conn = init_db(DB_PATH)
    if args.entities.strip():
        entities = [
            load_entity_config(conn, eid.strip()) for eid in args.entities.split(",") if eid.strip()
        ]
    else:
        entities = list_entity_configs(conn)
    conn.close()

    target_years: set[int] | None = None
    if args.years.strip():
        target_years = {int(p.strip()) for p in args.years.split(",") if p.strip()}
    limit = args.limit if args.limit > 0 else None

    for entity in entities:
        print(f"=== Sincronizando {entity.entity_id} ({entity.name}) ===")
        result = sync_entity(entity, target_years=target_years, limit=limit)
        print(f"  03={result['parse_03']} | 04={result['parse_04']} | audit={result['audit']}")


if __name__ == "__main__":
    main()
