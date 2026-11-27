"""Crawler idempotente para documentos LAIP en muniportales.org."""

from __future__ import annotations

import argparse
import hashlib
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from src.config import DB_PATH, RAW_DIR, EntityConfig
from src.db import init_db, load_entity_config
from src.normalize import clean_whitespace, parse_period_text

GUATEMALA_TZ = timezone(timedelta(hours=-6))

NUMERAL_SLUGS: dict[str, str] = {
    "03": "03-directorio-de-empleados",
    "04": "04-remuneraciones",
    "07": "07-presupuesto",
    "08": "08-ejecucion-presupuestaria",
}

NUMERAL_SUBFOLDERS: dict[str, tuple[tuple[str, str], ...]] = {
    "07": (
        ("ingresos", "a-presupuesto-de-ingresos"),
        ("egresos", "b-presupuesto-de-egresos"),
    ),
    "08": (
        ("ingresos", "a-ejecucion-de-ingresos"),
        ("egresos", "b-ejecucion-de-egresos"),
    ),
}

_PUBLISHED_RE = re.compile(r"Publicado:\s*(\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2})")
_YEAR_PATH_RE = re.compile(r"/(\d{4})/?$")


@dataclass(frozen=True)
class DiscoveredDocument:
    """Metadatos de un documento descubierto en el portal oficial."""

    entity_id: str
    numeral: str
    year: int
    month: int | None
    title_web: str
    source_url: str
    published_at: str | None
    doc_category: str = ""


def parse_published_at(meta_text: str) -> str | None:
    """Convierte la fecha 'Publicado: DD/MM/YYYY HH:MM' a ISO-8601 con zona horaria."""
    match = _PUBLISHED_RE.search(meta_text)
    if not match:
        return None
    dt = datetime.strptime(match.group(1), "%d/%m/%Y %H:%M").replace(tzinfo=GUATEMALA_TZ)
    return dt.isoformat()


def discover_year_urls(
    session: requests.Session,
    numeral_url: str,
    target_years: set[int] | None,
) -> dict[int, str]:
    """Descubre las URLs de cada año disponible dentro de un numeral."""
    resp = session.get(numeral_url, timeout=30)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    current_year = datetime.now(GUATEMALA_TZ).year
    year_urls: dict[int, str] = {current_year: numeral_url}

    for anchor in soup.find_all("a", href=True):
        href_raw = anchor.get("href")
        if not isinstance(href_raw, str):
            continue
        match = _YEAR_PATH_RE.search(href_raw.strip())
        if match:
            yr = int(match.group(1))
            year_urls[yr] = urljoin(numeral_url, href_raw.strip())

    if target_years is not None:
        return {yr: url for yr, url in year_urls.items() if yr in target_years}
    return year_urls


def parse_doc_items(
    html: str,
    entity_id: str,
    numeral: str,
    fallback_year: int,
    base_url: str,
    doc_category: str = "",
) -> list[DiscoveredDocument]:
    """Extrae la lista de documentos desde una página de muniportales.org."""
    soup = BeautifulSoup(html, "html.parser")
    docs: list[DiscoveredDocument] = []

    for item in soup.select(".doc-item"):
        name_el = item.select_one(".doc-name")
        meta_el = item.select_one(".doc-meta")
        link_el = item.select_one("a.view-btn[href]")
        if link_el is None:
            link_el = item.select_one("a[href]")
        if link_el is None:
            continue

        href_raw = link_el.get("href")
        if not isinstance(href_raw, str) or not href_raw.strip():
            continue

        title_web = clean_whitespace(name_el.get_text() if name_el else link_el.get_text())
        meta_text = clean_whitespace(meta_el.get_text() if meta_el else "")
        source_url = urljoin(base_url, href_raw.strip())
        published_at = parse_published_at(meta_text)

        parsed_year, parsed_month, _ = parse_period_text(title_web, fallback_year=fallback_year)
        doc_year = parsed_year if parsed_year is not None else fallback_year

        docs.append(
            DiscoveredDocument(
                entity_id=entity_id,
                numeral=numeral,
                year=doc_year,
                month=parsed_month,
                title_web=title_web or Path(urlparse(source_url).path).name,
                source_url=source_url,
                published_at=published_at,
                doc_category=doc_category,
            )
        )
    return docs


def compute_sha256(file_path: Path) -> str:
    """Calcula el hash SHA-256 de un archivo local."""
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_local_file(
    session: requests.Session,
    doc: DiscoveredDocument,
    force: bool = False,
) -> tuple[Path, str, int, int]:
    """Descarga el documento de forma idempotente y devuelve ruta, sha256, tamaño y HTTP."""
    filename = Path(urlparse(doc.source_url).path).name or "documento.pdf"
    dest_dir = RAW_DIR / doc.entity_id / doc.numeral
    if doc.doc_category:
        dest_dir = dest_dir / doc.doc_category
    dest_dir = dest_dir / str(doc.year)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / filename

    if dest_path.exists() and not force:
        sha256 = compute_sha256(dest_path)
        size_bytes = dest_path.stat().st_size
        return (dest_path, sha256, size_bytes, 200)

    resp = session.get(doc.source_url, timeout=60)
    http_status = resp.status_code
    resp.raise_for_status()

    tmp_path = dest_path.with_suffix(f"{dest_path.suffix}.tmp")
    tmp_path.write_bytes(resp.content)
    tmp_path.replace(dest_path)

    sha256 = compute_sha256(dest_path)
    size_bytes = dest_path.stat().st_size
    return (dest_path, sha256, size_bytes, http_status)


def upsert_document(
    conn: sqlite3.Connection,
    doc: DiscoveredDocument,
    local_path: Path,
    sha256: str,
    size_bytes: int,
    http_status: int,
) -> str:
    """Inserta o actualiza el registro de evidencia del documento en SQLite."""
    now = datetime.now(UTC).isoformat()
    rel_path = str(local_path)
    existing = conn.execute(
        "SELECT id, sha256 FROM documents WHERE entity_id = ? AND source_url = ?",
        (doc.entity_id, doc.source_url),
    ).fetchone()

    if existing is None:
        conn.execute(
            """
            INSERT INTO documents (
                entity_id, numeral, doc_category, year, month, title_web, source_url,
                published_at, captured_at, file_size_bytes, sha256,
                local_path, http_status, parse_status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
            """,
            (
                doc.entity_id,
                doc.numeral,
                doc.doc_category,
                doc.year,
                doc.month,
                doc.title_web,
                doc.source_url,
                doc.published_at,
                now,
                size_bytes,
                sha256,
                rel_path,
                http_status,
            ),
        )
        return "inserted"

    prev_sha: str | None = existing["sha256"]
    if prev_sha == sha256:
        conn.execute(
            """
            UPDATE documents
            SET doc_category = ?, title_web = ?, published_at = ?, local_path = ?, http_status = ?
            WHERE id = ?
            """,
            (
                doc.doc_category,
                doc.title_web,
                doc.published_at,
                rel_path,
                http_status,
                existing["id"],
            ),
        )
        return "unchanged"

    notes = f"Archivo actualizado en origen; sha256 anterior={prev_sha}"
    conn.execute(
        """
        UPDATE documents
        SET doc_category = ?, title_web = ?, published_at = ?, captured_at = ?,
            file_size_bytes = ?, sha256 = ?, local_path = ?,
            http_status = ?, parse_status = 'pending', notes = ?
        WHERE id = ?
        """,
        (
            doc.doc_category,
            doc.title_web,
            doc.published_at,
            now,
            size_bytes,
            sha256,
            rel_path,
            http_status,
            notes,
            existing["id"],
        ),
    )
    return "updated"


def crawl_entity_numeral(
    entity: EntityConfig,
    numeral: str,
    target_years: set[int] | None = None,
    limit: int | None = None,
    force_download: bool = False,
    db_path: Path = DB_PATH,
) -> dict[str, int]:
    """Ejecuta el crawling e ingesta de documentos para una entidad y numeral."""
    if numeral not in NUMERAL_SLUGS:
        msg = f"Numeral no soportado aún: {numeral!r}"
        raise ValueError(msg)

    conn = init_db(db_path)
    session = requests.Session()
    session.headers.update({"User-Agent": "LaInformacionPublica/0.1 (auditoria-ciudadana)"})

    numeral_url = urljoin(entity.base_url, f"{NUMERAL_SLUGS[numeral]}/")
    subfolders: tuple[tuple[str, str], ...] = NUMERAL_SUBFOLDERS.get(numeral, (("", ""),))

    discovered: list[DiscoveredDocument] = []
    seen_years: set[int] = set()
    for doc_category, sub_slug in subfolders:
        target_url = urljoin(numeral_url, f"{sub_slug}/") if sub_slug else numeral_url
        year_urls = discover_year_urls(session, target_url, target_years)
        seen_years.update(year_urls.keys())
        for yr in sorted(year_urls.keys(), reverse=True):
            page_url = year_urls[yr]
            resp = session.get(page_url, timeout=30)
            resp.raise_for_status()
            items = parse_doc_items(
                html=resp.text,
                entity_id=entity.entity_id,
                numeral=numeral,
                fallback_year=yr,
                base_url=page_url,
                doc_category=doc_category,
            )
            discovered.extend(items)

    if limit is not None and limit > 0:
        # Si hay varios años solicitados, reparte de forma equilibrada tomando los más recientes.
        if len(seen_years) > 1:
            per_year = max(1, limit // len(seen_years))
            selected: list[DiscoveredDocument] = []
            by_year: dict[int, list[DiscoveredDocument]] = {}
            for d in discovered:
                by_year.setdefault(d.year, []).append(d)
            for yr in sorted(by_year.keys(), reverse=True):
                selected.extend(by_year[yr][-per_year:])
            discovered = selected[:limit]
        else:
            discovered = discovered[-limit:]

    stats = {"discovered": len(discovered), "inserted": 0, "updated": 0, "unchanged": 0}
    for doc in discovered:
        local_path, sha256, size_bytes, http_status = ensure_local_file(
            session, doc, force=force_download
        )
        outcome = upsert_document(conn, doc, local_path, sha256, size_bytes, http_status)
        stats[outcome] += 1

    conn.commit()
    conn.close()
    return stats


def parse_args() -> argparse.Namespace:
    """Procesa argumentos de línea de comandos del crawler."""
    parser = argparse.ArgumentParser(description="Crawler LAIP para muniportales.org")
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
    print(f"Crawler completado [{entity.entity_id} numeral {args.numeral}]: {stats}")


if __name__ == "__main__":
    main()
