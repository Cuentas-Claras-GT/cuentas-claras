"""Punto de entrada CLI y fachada de ingesta multi-proveedor."""

from __future__ import annotations

import argparse
from pathlib import Path

from src.adapters.persistence.db import init_db, load_entity_config
from src.adapters.persistence.sqlite_repository import SqliteDocumentRepository
from src.adapters.providers.registry import create_default_registry
from src.application.ingest_documents import IngestDocumentsUseCase
from src.domain.models import PublicEntity
from src.domain.ports import ProviderRegistry
from src.domain.settings import DB_PATH, RAW_DIR


def crawl_entity_numeral(
    entity: PublicEntity,
    numeral: str,
    target_years: set[int] | None = None,
    limit: int | None = None,
    force_download: bool = False,
    db_path: Path = DB_PATH,
    raw_dir: Path = RAW_DIR,
    provider_registry: ProviderRegistry | None = None,
) -> dict[str, int]:
    """Ejecuta la ingesta de documentos para una entidad y numeral usando su proveedor."""
    conn = init_db(db_path)
    try:
        registry = provider_registry or create_default_registry()
        use_case = IngestDocumentsUseCase(
            provider_registry=registry,
            document_repo=SqliteDocumentRepository(conn),
            raw_dir=raw_dir,
        )
        stats = use_case.execute(
            entity=entity,
            numeral=numeral,
            target_years=target_years,
            limit=limit,
            force_download=force_download,
        )
        return stats.as_dict()
    finally:
        conn.close()


def parse_args() -> argparse.Namespace:
    """Procesa argumentos de línea de comandos del crawler."""
    parser = argparse.ArgumentParser(description="Ingesta LAIP multi-proveedor")
    parser.add_argument("--entity", default="gt-muni-quetzaltenango", help="ID de la entidad")
    parser.add_argument("--numeral", default="03", help="Numeral LAIP (por defecto: 03)")
    parser.add_argument(
        "--years",
        default="",
        help="Años separados por coma (ej. 2026,2025). Vacío = todos.",
    )
    parser.add_argument("--limit", type=int, default=0, help="Máximo de documentos a descargar")
    parser.add_argument("--force", action="store_true", help="Forzar re-descarga de archivos")
    return parser.parse_args()


def main() -> None:
    """Punto de entrada CLI del crawler."""
    args = parse_args()
    conn = init_db(DB_PATH)
    entity = load_entity_config(conn, args.entity)
    conn.close()
    target_years: set[int] | None = None
    if args.years.strip():
        target_years = {int(part.strip()) for part in args.years.split(",") if part.strip()}

    limit = args.limit if args.limit > 0 else None
    stats = crawl_entity_numeral(
        entity=entity,
        numeral=args.numeral,
        target_years=target_years,
        limit=limit,
        force_download=args.force,
    )
    print(
        f"Ingesta completada [{entity.entity_id} proveedor={entity.provider_id} "
        f"numeral={args.numeral}]: {stats}"
    )


if __name__ == "__main__":
    main()
