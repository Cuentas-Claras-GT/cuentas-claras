"""Gestión de esquema SQLite, entidades compartidas y reconciliación de personas."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from src.adapters.persistence.schema import SCHEMA_SQL
from src.adapters.persistence.sqlite_repository import SqliteEntityRepository
from src.domain.models import PublicEntity
from src.domain.normalize import is_valid_person_name, normalize_person_name, normalize_text
from src.domain.settings import DB_PATH, ENTITIES


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    """Abre una conexión SQLite configurada con claves foráneas y WAL."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA cache_size = -64000;")
    return conn


def sync_entities(conn: sqlite3.Connection) -> None:
    """Registra o actualiza las entidades configuradas en `ENTITIES`."""
    now = datetime.now(UTC).isoformat()
    for entity in ENTITIES.values():
        upsert_entity(conn, entity, now)


def upsert_entity(conn: sqlite3.Connection, entity: PublicEntity, timestamp: str) -> None:
    """Inserta o actualiza una entidad pública en la tabla `entities`."""
    SqliteEntityRepository(conn).upsert_entity(entity, timestamp)


def _migrate_schema(conn: sqlite3.Connection) -> None:
    """Aplica migraciones idempotentes sobre bases SQLite existentes."""
    entity_cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(entities)").fetchall()}
    if "provider_id" not in entity_cols:
        conn.execute(
            "ALTER TABLE entities ADD COLUMN provider_id TEXT NOT NULL DEFAULT 'muniportales';"
        )
    if "provider_key" not in entity_cols:
        conn.execute("ALTER TABLE entities ADD COLUMN provider_key TEXT NOT NULL DEFAULT '';")
        conn.execute(
            "UPDATE entities SET provider_key = muniportales_slug WHERE provider_key = '';"
        )
    if "base_url" not in entity_cols:
        conn.execute("ALTER TABLE entities ADD COLUMN base_url TEXT NOT NULL DEFAULT '';")
        conn.execute(
            "UPDATE entities SET base_url = 'https://muniportales.org/' || provider_key "
            "|| '/decreto-57-2008/' WHERE base_url = '' AND provider_id = 'muniportales';"
        )

    doc_cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(documents)").fetchall()}
    if "provider_id" not in doc_cols:
        conn.execute(
            "ALTER TABLE documents ADD COLUMN provider_id TEXT NOT NULL DEFAULT 'muniportales';"
        )
    if "doc_category" not in doc_cols:
        conn.execute("ALTER TABLE documents ADD COLUMN doc_category TEXT NOT NULL DEFAULT '';")

    audit_cols = {
        str(r["name"]) for r in conn.execute("PRAGMA table_info(audit_findings)").fetchall()
    }
    if "verification_status" not in audit_cols:
        conn.execute(
            "ALTER TABLE audit_findings "
            "ADD COLUMN verification_status TEXT NOT NULL DEFAULT 'unverified';"
        )
    if "verification_score" not in audit_cols:
        conn.execute("ALTER TABLE audit_findings ADD COLUMN verification_score REAL;")


def init_db(db_path: Path = DB_PATH) -> sqlite3.Connection:
    """Inicializa el esquema de la base de datos y sincroniza entidades."""
    conn = get_connection(db_path)
    cols = {
        str(r["name"]) for r in conn.execute("PRAGMA table_info(remuneration_entries)").fetchall()
    }
    if cols and "entry_index" not in cols:
        conn.execute("DROP TABLE remuneration_entries;")
    conn.executescript(SCHEMA_SQL)
    _migrate_schema(conn)
    sync_entities(conn)
    conn.commit()
    return conn


def get_or_create_person(conn: sqlite3.Connection, entity_id: str, raw_name: str) -> int:
    """Obtiene o crea una persona usando su nombre normalizado canónico."""
    norm_name = normalize_person_name(raw_name)
    row = conn.execute(
        "SELECT id FROM people WHERE entity_id = ? AND normalized_name = ?",
        (entity_id, norm_name),
    ).fetchone()
    if row is not None:
        conn.execute("UPDATE people SET raw_name_latest = ? WHERE id = ?", (raw_name, row["id"]))
        return int(row["id"])

    cur = conn.execute(
        "INSERT INTO people (entity_id, normalized_name, raw_name_latest) VALUES (?, ?, ?)",
        (entity_id, norm_name, raw_name),
    )
    assert cur.lastrowid is not None
    return int(cur.lastrowid)


def get_or_create_org_unit(conn: sqlite3.Connection, entity_id: str, raw_org_unit: str) -> int:
    """Obtiene o crea una dependencia normalizada en la entidad."""
    norm_unit = normalize_text(raw_org_unit) or "SIN DEPENDENCIA"
    row = conn.execute(
        "SELECT id FROM org_units WHERE entity_id = ? AND normalized_name = ?",
        (entity_id, norm_unit),
    ).fetchone()
    if row is not None:
        conn.execute(
            "UPDATE org_units SET raw_name_latest = ? WHERE id = ?", (raw_org_unit, row["id"])
        )
        return int(row["id"])

    cur = conn.execute(
        "INSERT INTO org_units (entity_id, normalized_name, raw_name_latest) VALUES (?, ?, ?)",
        (entity_id, norm_unit, raw_org_unit),
    )
    assert cur.lastrowid is not None
    return int(cur.lastrowid)


def refresh_people_periods(conn: sqlite3.Connection, entity_id: str) -> None:
    """Recalcula `first_seen_period` y `last_seen_period` combinando directorio y planilla."""
    conn.execute(
        """
        UPDATE people
        SET
            first_seen_period = (
                SELECT MIN(p_val) FROM (
                    SELECT period AS p_val FROM directory_entries
                    WHERE person_id = people.id AND period IS NOT NULL
                    UNION ALL
                    SELECT period AS p_val FROM remuneration_entries
                    WHERE person_id = people.id AND period IS NOT NULL
                )
            ),
            last_seen_period = (
                SELECT MAX(p_val) FROM (
                    SELECT period AS p_val FROM directory_entries
                    WHERE person_id = people.id AND period IS NOT NULL
                    UNION ALL
                    SELECT period AS p_val FROM remuneration_entries
                    WHERE person_id = people.id AND period IS NOT NULL
                )
            )
        WHERE entity_id = ?
        """,
        (entity_id,),
    )


def reconcile_people(conn: sqlite3.Connection, entity_id: str) -> dict[str, int]:
    """Re-normaliza nombres existentes, fusiona duplicados y elimina registros inválidos."""
    rows = conn.execute(
        """
        SELECT id, normalized_name, raw_name_latest
        FROM people
        WHERE entity_id = ?
        ORDER BY id ASC
        """,
        (entity_id,),
    ).fetchall()

    grouped: dict[str, list[int]] = {}
    invalid_ids: list[int] = []
    for row in rows:
        pid = int(row["id"])
        canonical = normalize_person_name(str(row["raw_name_latest"] or row["normalized_name"]))
        if not is_valid_person_name(canonical):
            invalid_ids.append(pid)
            continue
        grouped.setdefault(canonical, []).append(pid)

    for pid in invalid_ids:
        conn.execute("DELETE FROM directory_entries WHERE person_id = ?", (pid,))
        conn.execute("DELETE FROM remuneration_entries WHERE person_id = ?", (pid,))
        conn.execute("DELETE FROM people WHERE id = ?", (pid,))

    merged = 0
    for pids in grouped.values():
        keep_id = pids[0]
        for dup_id in pids[1:]:
            conn.execute(
                "UPDATE OR IGNORE directory_entries SET person_id = ? WHERE person_id = ?",
                (keep_id, dup_id),
            )
            conn.execute("DELETE FROM directory_entries WHERE person_id = ?", (dup_id,))
            conn.execute(
                "UPDATE OR IGNORE remuneration_entries SET person_id = ? WHERE person_id = ?",
                (keep_id, dup_id),
            )
            conn.execute("DELETE FROM remuneration_entries WHERE person_id = ?", (dup_id,))
            conn.execute("DELETE FROM people WHERE id = ?", (dup_id,))
            merged += 1

    for canonical, pids in grouped.items():
        conn.execute(
            "UPDATE people SET normalized_name = ? WHERE id = ?",
            (canonical, pids[0]),
        )

    refresh_people_periods(conn, entity_id)
    conn.commit()
    return {
        "before": len(rows),
        "after": len(grouped),
        "merged": merged,
        "invalid_removed": len(invalid_ids),
    }


def load_entity_config(conn: sqlite3.Connection, entity_id: str) -> PublicEntity:
    """Obtiene la configuración de una entidad desde memoria o SQLite."""
    if entity_id in ENTITIES:
        return ENTITIES[entity_id]
    return SqliteEntityRepository(conn).get_entity(entity_id)


def list_entity_configs(conn: sqlite3.Connection) -> list[PublicEntity]:
    """Lista todas las entidades registradas en SQLite."""
    return SqliteEntityRepository(conn).list_entities()
