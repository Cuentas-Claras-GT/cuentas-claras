"""Descubridor de municipalidades activas en muniportales.org."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from src.config import DB_PATH, EntityConfig
from src.db import init_db, upsert_entity

# Catálogo inicial: municipios de Quetzaltenango, cabeceras departamentales y otros en laip.gt
CANDIDATE_MUNICIPALITIES: tuple[tuple[str, str, str], ...] = (
    # Quetzaltenango (24 municipios)
    ("quetzaltenango", "Municipalidad de Quetzaltenango", "Quetzaltenango"),
    ("salcaja", "Municipalidad de Salcajá", "Quetzaltenango"),
    ("olintepeque", "Municipalidad de Olintepeque", "Quetzaltenango"),
    ("sancarlossija", "Municipalidad de San Carlos Sija", "Quetzaltenango"),
    ("sibilia", "Municipalidad de Sibilia", "Quetzaltenango"),
    ("cabrican", "Municipalidad de Cabricán", "Quetzaltenango"),
    ("cajola", "Municipalidad de Cajolá", "Quetzaltenango"),
    ("sanmiguelziguila", "Municipalidad de San Miguel Sigüilá", "Quetzaltenango"),
    ("sanmiguelsiguila", "Municipalidad de San Miguel Sigüilá", "Quetzaltenango"),
    ("sanjuanoztuncalco", "Municipalidad de San Juan Ostuncalco", "Quetzaltenango"),
    ("ostuncalco", "Municipalidad de San Juan Ostuncalco", "Quetzaltenango"),
    ("sanmateo", "Municipalidad de San Mateo", "Quetzaltenango"),
    ("concepcionchiquirichapa", "Municipalidad de Concepción Chiquirichapa", "Quetzaltenango"),
    ("sanmartinsacatepequez", "Municipalidad de San Martín Sacatepéquez", "Quetzaltenango"),
    ("almolonga", "Municipalidad de Almolonga", "Quetzaltenango"),
    ("cantel", "Municipalidad de Cantel", "Quetzaltenango"),
    ("huitan", "Municipalidad de Huitán", "Quetzaltenango"),
    ("zunil", "Municipalidad de Zunil", "Quetzaltenango"),
    ("colomba", "Municipalidad de Colomba Costa Cuca", "Quetzaltenango"),
    ("sanfranciscolaunion", "Municipalidad de San Francisco La Unión", "Quetzaltenango"),
    ("elpalmar", "Municipalidad de El Palmar", "Quetzaltenango"),
    ("coatepeque", "Municipalidad de Coatepeque", "Quetzaltenango"),
    ("genova", "Municipalidad de Génova", "Quetzaltenango"),
    ("florescostacuca", "Municipalidad de Flores Costa Cuca", "Quetzaltenango"),
    ("laesperanza", "Municipalidad de La Esperanza", "Quetzaltenango"),
    ("palestinadelosaltos", "Municipalidad de Palestina de Los Altos", "Quetzaltenango"),
    # Cabeceras departamentales y municipios conocidos en *.laip.gt
    ("guatemala", "Municipalidad de Guatemala", "Guatemala"),
    ("antiguaguatemala", "Municipalidad de Antigua Guatemala", "Sacatepéquez"),
    ("chimaltenango", "Municipalidad de Chimaltenango", "Chimaltenango"),
    ("sanmartinjilotepeque", "Municipalidad de San Martín Jilotepeque", "Chimaltenango"),
    ("escuintla", "Municipalidad de Escuintla", "Escuintla"),
    ("cuilapa", "Municipalidad de Cuilapa", "Santa Rosa"),
    ("solola", "Municipalidad de Sololá", "Sololá"),
    ("totonicapan", "Municipalidad de Totonicapán", "Totonicapán"),
    ("mazatenango", "Municipalidad de Mazatenango", "Suchitepéquez"),
    ("retalhuleu", "Municipalidad de Retalhuleu", "Retalhuleu"),
    ("sanmarcos", "Municipalidad de San Marcos", "San Marcos"),
    ("huehuetenango", "Municipalidad de Huehuetenango", "Huehuetenango"),
    ("lademocracia", "Municipalidad de La Democracia", "Huehuetenango"),
    ("santacruzdelquiche", "Municipalidad de Santa Cruz del Quiché", "Quiché"),
    ("salama", "Municipalidad de Salamá", "Baja Verapaz"),
    ("coban", "Municipalidad de Cobán", "Alta Verapaz"),
    ("flores", "Municipalidad de Flores", "Petén"),
    ("puertobarrios", "Municipalidad de Puerto Barrios", "Izabal"),
    ("zacapa", "Municipalidad de Zacapa", "Zacapa"),
    ("chiquimula", "Municipalidad de Chiquimula", "Chiquimula"),
    ("jalapa", "Municipalidad de Jalapa", "Jalapa"),
    ("jutiapa", "Municipalidad de Jutiapa", "Jutiapa"),
    ("guastatoya", "Municipalidad de Guastatoya", "El Progreso"),
)


@dataclass(frozen=True)
class ProbeResult:
    """Resultado de verificar un slug municipal en muniportales.org."""

    slug: str
    name: str
    department: str
    active: bool
    http_status: int
    doc_count_current_year: int
    years_available: tuple[str, ...]
    url: str


def probe_municipality(slug: str, name: str, department: str) -> ProbeResult:
    """Verifica si un municipio tiene portal activo en muniportales.org."""
    url = f"https://muniportales.org/{slug}/decreto-57-2008/03-directorio-de-empleados/"
    try:
        resp = requests.get(
            url,
            timeout=15,
            headers={"User-Agent": "LaInformacionPublica/0.1 (descubrimiento)"},
        )
    except requests.RequestException:
        return ProbeResult(
            slug=slug,
            name=name,
            department=department,
            active=False,
            http_status=0,
            doc_count_current_year=0,
            years_available=(),
            url=url,
        )

    if resp.status_code != 200:
        return ProbeResult(
            slug=slug,
            name=name,
            department=department,
            active=False,
            http_status=resp.status_code,
            doc_count_current_year=0,
            years_available=(),
            url=url,
        )

    soup = BeautifulSoup(resp.text, "html.parser")
    doc_items = soup.select(".doc-item")
    years: list[str] = []
    for a in soup.find_all("a", href=True):
        href = str(a.get("href") or "")
        text = a.get_text(strip=True)
        if f"/{slug}/decreto-57-2008/03-directorio-de-empleados/" in href and text.isdigit():
            years.append(text)

    has_published_docs = bool(doc_items) or bool(years)
    return ProbeResult(
        slug=slug,
        name=name,
        department=department,
        active=has_published_docs,
        http_status=resp.status_code,
        doc_count_current_year=len(doc_items),
        years_available=tuple(sorted(set(years), reverse=True)),
        url=url,
    )


def discover_municipalities(
    register: bool = False,
    db_path: Path = DB_PATH,
) -> list[ProbeResult]:
    """Escanea los municipios candidatos y opcionalmente los registra en SQLite."""
    results: list[ProbeResult] = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [
            pool.submit(probe_municipality, slug, name, dept)
            for slug, name, dept in CANDIDATE_MUNICIPALITIES
        ]
        for future in as_completed(futures):
            results.append(future.result())

    results.sort(key=lambda r: (not r.active, r.department, r.slug))

    if register:
        conn = init_db(db_path)
        now = datetime.now(UTC).isoformat()
        for res in results:
            if not res.active:
                continue
            entity_id = f"gt-muni-{res.slug}"
            portal_url = f"https://muni{res.slug}.laip.gt/"
            if res.slug == "quetzaltenango":
                portal_url = "https://munixela.laip.gt/"
            upsert_entity(
                conn,
                EntityConfig(
                    entity_id=entity_id,
                    name=res.name,
                    country="GT",
                    portal_url=portal_url,
                    muniportales_slug=res.slug,
                    base_url=f"https://muniportales.org/{res.slug}/decreto-57-2008/",
                ),
                now,
            )
        conn.commit()
        conn.close()

    return results


def parse_args() -> argparse.Namespace:
    """Procesa argumentos CLI del descubridor."""
    parser = argparse.ArgumentParser(description="Descubre municipalidades en muniportales.org")
    parser.add_argument(
        "--register",
        action="store_true",
        help="Registrar las municipalidades activas en data/laip.db",
    )
    return parser.parse_args()


def main() -> None:
    """Punto de entrada CLI del descubridor."""
    args = parse_args()
    results = discover_municipalities(register=args.register)
    active = [r for r in results if r.active]
    print(f"Consultados: {len(results)} | Activos en muniportales.org: {len(active)}")
    for r in active:
        yrs = ",".join(r.years_available) if r.years_available else "solo actual"
        print(
            f"  [OK] {r.slug:<24} | {r.department:<15} | "
            f"{r.doc_count_current_year:>2} PDFs año actual | años prev: {yrs}"
        )


if __name__ == "__main__":
    main()
