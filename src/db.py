"""Gestión de esquema SQLite, entidades compartidas y reconciliación de personas."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from src.config import DB_PATH, ENTITIES, EntityConfig
from src.db_schema import SCHEMA_SQL
from src.normalize import is_valid_person_name, normalize_person_name, normalize_text


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    """Abre una conexión SQLite configurada con claves foráneas y WAL."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def sync_entities(conn: sqlite3.Connection) -> None:
    """Registra o actualiza las entidades configuradas en `ENTITIES`."""
    now = datetime.now(UTC).isoformat()
    for entity in ENTITIES.values():
        upsert_entity(conn, entity, now)


def upsert_entity(conn: sqlite3.Connection, entity: EntityConfig, timestamp: str) -> None:
    """Inserta o actualiza una entidad pública en la tabla `entities`."""
    conn.execute(
        """
        INSERT INTO entities (id, name, country, portal_url, muniportales_slug, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            name = excluded.name,
            country = excluded.country,
            portal_url = excluded.portal_url,
            muniportales_slug = excluded.muniportales_slug
        """,
        (
            entity.entity_id,
            entity.name,
            entity.country,
            entity.portal_url,
            entity.muniportales_slug,
            timestamp,
        ),
    )


def init_db(db_path: Path = DB_PATH) -> sqlite3.Connection:
    """Inicializa el esquema de la base de datos y sincroniza entidades."""
    conn = get_connection(db_path)
    cols = {
        str(r["name"]) for r in conn.execute("PRAGMA table_info(remuneration_entries)").fetchall()
    }
    if cols and "entry_index" not in cols:
        conn.execute("DROP TABLE remuneration_entries;")
    conn.executescript(SCHEMA_SQL)
    doc_cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(documents)").fetchall()}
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


def _row_to_entity_config(row: sqlite3.Row) -> EntityConfig:
    slug = str(row["muniportales_slug"])
    return EntityConfig(
        entity_id=str(row["id"]),
        name=str(row["name"]),
        country=str(row["country"]),
        portal_url=str(row["portal_url"]),
        muniportales_slug=slug,
        base_url=f"https://muniportales.org/{slug}/decreto-57-2008/",
    )


def load_entity_config(conn: sqlite3.Connection, entity_id: str) -> EntityConfig:
    """Obtiene la configuración de una entidad desde memoria o SQLite."""
    if entity_id in ENTITIES:
        return ENTITIES[entity_id]
    row = conn.execute(
        "SELECT id, name, country, portal_url, muniportales_slug FROM entities WHERE id = ?",
        (entity_id,),
    ).fetchone()
    if row is None:
        msg = f"Entidad no registrada en SQLite: {entity_id!r}"
        raise KeyError(msg)
    return _row_to_entity_config(row)


def list_entity_configs(conn: sqlite3.Connection) -> list[EntityConfig]:
    """Lista todas las entidades registradas en SQLite."""
    rows = conn.execute(
        "SELECT id, name, country, portal_url, muniportales_slug FROM entities ORDER BY id"
    ).fetchall()
    return [_row_to_entity_config(row) for row in rows]
