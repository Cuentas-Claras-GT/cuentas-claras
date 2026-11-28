"""Punto de entrada CLI para descubrir entidades activas en cualquier proveedor."""

from __future__ import annotations

import argparse
from pathlib import Path

from src.adapters.persistence.db import init_db
from src.adapters.persistence.sqlite_repository import SqliteEntityRepository
from src.adapters.providers.registry import create_default_registry
from src.application.discover_entities import DiscoverEntitiesUseCase
from src.domain.models import EntityProbeResult
from src.domain.ports import ProviderRegistry
from src.domain.settings import DB_PATH


def discover_municipalities(
    register: bool = False,
    provider_id: str = "muniportales",
    db_path: Path = DB_PATH,
    provider_registry: ProviderRegistry | None = None,
) -> list[EntityProbeResult]:
    """Escanea entidades candidatas en un proveedor y opcionalmente las registra en SQLite."""
    registry = provider_registry or create_default_registry()
    conn = init_db(db_path) if register else None
    try:
        entity_repo = SqliteEntityRepository(conn) if conn is not None else None
        use_case = DiscoverEntitiesUseCase(
            provider_registry=registry,
            entity_repo=entity_repo,
        )
        return use_case.execute(provider_id=provider_id, register=register)
    finally:
        if conn is not None:
            conn.close()


def parse_args() -> argparse.Namespace:
    """Procesa argumentos CLI del descubridor."""
    parser = argparse.ArgumentParser(description="Descubre entidades activas por proveedor")
    parser.add_argument(
        "--provider",
        default="muniportales",
        help="Proveedor a consultar (ej. muniportales, transparenciamunicipal)",
    )
    parser.add_argument(
        "--register",
        action="store_true",
        help="Registrar las entidades activas en data/laip.db",
    )
    return parser.parse_args()


def main() -> None:
    """Punto de entrada CLI del descubridor."""
    args = parse_args()
    results = discover_municipalities(register=args.register, provider_id=args.provider)
    active = [r for r in results if r.active]
    print(f"Consultados: {len(results)} | Activos en {args.provider}: {len(active)}")
    for r in active:
        yrs = ",".join(r.years_available) if r.years_available else "solo actual"
        print(
            f"  [OK] {r.provider_key:<24} | {r.region:<15} | "
            f"{r.doc_count_current_year:>2} docs año actual | años prev: {yrs}"
        )


if __name__ == "__main__":
    main()
