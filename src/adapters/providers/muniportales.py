"""Adaptador de proveedor para portales alojados en muniportales.org (*.laip.gt)."""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from src.adapters.providers.http_downloader import download_http_document
from src.domain.models import (
    DiscoveredDocument,
    DownloadedDocument,
    EntityProbeResult,
    PublicEntity,
)
from src.domain.normalize import clean_whitespace, parse_period_text

PROVIDER_ID = "muniportales"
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

CANDIDATE_MUNICIPALITIES: tuple[tuple[str, str, str], ...] = (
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


def parse_published_at(meta_text: str) -> str | None:
    """Convierte la fecha 'Publicado: DD/MM/YYYY HH:MM' a ISO-8601 con zona horaria."""
    match = _PUBLISHED_RE.search(meta_text)
    if not match:
        return None
    dt = datetime.strptime(match.group(1), "%d/%m/%Y %H:%M").replace(tzinfo=GUATEMALA_TZ)
    return dt.isoformat()


def parse_doc_items(
    html: str,
    entity_id: str,
    numeral: str,
    fallback_year: int,
    base_url: str,
    doc_category: str = "",
) -> list[DiscoveredDocument]:
    """Extrae la lista de documentos desde una página HTML de muniportales.org."""
    soup = BeautifulSoup(html, "html.parser")
    docs: list[DiscoveredDocument] = []

    for item in soup.select(".doc-item"):
        name_el = item.select_one(".doc-name")
        meta_el = item.select_one(".doc-meta")
        link_el = item.select_one("a.view-btn[href]") or item.select_one("a[href]")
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
                provider_id=PROVIDER_ID,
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


class MuniportalesDocumentProvider:
    """Implementación de `DocumentProvider` para muniportales.org."""

    def __init__(self, session: requests.Session | None = None) -> None:
        self._session = session or requests.Session()
        self._session.headers.setdefault(
            "User-Agent", "LaInformacionPublica/0.1 (auditoria-ciudadana)"
        )

    @property
    def provider_id(self) -> str:
        return PROVIDER_ID

    @property
    def supported_numerals(self) -> frozenset[str]:
        return frozenset(NUMERAL_SLUGS.keys())

    def _discover_year_urls(
        self,
        numeral_url: str,
        target_years: set[int] | None,
    ) -> dict[int, str]:
        resp = self._session.get(numeral_url, timeout=30)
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

    def discover_documents(
        self,
        entity: PublicEntity,
        numeral: str,
        target_years: set[int] | None = None,
    ) -> list[DiscoveredDocument]:
        if numeral not in NUMERAL_SLUGS:
            msg = f"Numeral no soportado en {PROVIDER_ID}: {numeral!r}"
            raise ValueError(msg)

        numeral_url = urljoin(entity.base_url, f"{NUMERAL_SLUGS[numeral]}/")
        subfolders: tuple[tuple[str, str], ...] = NUMERAL_SUBFOLDERS.get(numeral, (("", ""),))

        discovered: list[DiscoveredDocument] = []
        for doc_category, sub_slug in subfolders:
            target_url = urljoin(numeral_url, f"{sub_slug}/") if sub_slug else numeral_url
            year_urls = self._discover_year_urls(target_url, target_years)
            for yr in sorted(year_urls.keys(), reverse=True):
                page_url = year_urls[yr]
                resp = self._session.get(page_url, timeout=30)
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
        return discovered

    def download_document(
        self,
        doc: DiscoveredDocument,
        dest_dir: Path,
        force: bool = False,
    ) -> DownloadedDocument:
        return download_http_document(self._session, doc, dest_dir=dest_dir, force=force)


class MuniportalesDiscoveryProvider:
    """Implementación de `EntityDiscoveryProvider` para muniportales.org."""

    @property
    def provider_id(self) -> str:
        return PROVIDER_ID

    def probe_municipality(self, slug: str, name: str, region: str) -> EntityProbeResult:
        """Verifica si un municipio tiene portal activo en muniportales.org."""
        base_url = f"https://muniportales.org/{slug}/decreto-57-2008/"
        url = f"{base_url}03-directorio-de-empleados/"
        portal_url = (
            "https://munixela.laip.gt/"
            if slug == "quetzaltenango"
            else f"https://muni{slug}.laip.gt/"
        )
        try:
            resp = requests.get(
                url,
                timeout=15,
                headers={"User-Agent": "LaInformacionPublica/0.1 (descubrimiento)"},
            )
        except requests.RequestException:
            return EntityProbeResult(
                provider_id=PROVIDER_ID,
                provider_key=slug,
                name=name,
                region=region,
                active=False,
                http_status=0,
                doc_count_current_year=0,
                years_available=(),
                portal_url=portal_url,
                base_url=base_url,
            )

        if resp.status_code != 200:
            return EntityProbeResult(
                provider_id=PROVIDER_ID,
                provider_key=slug,
                name=name,
                region=region,
                active=False,
                http_status=resp.status_code,
                doc_count_current_year=0,
                years_available=(),
                portal_url=portal_url,
                base_url=base_url,
            )

        soup = BeautifulSoup(resp.text, "html.parser")
        doc_items = soup.select(".doc-item")
        years: list[str] = []
        for anchor in soup.find_all("a", href=True):
            href = str(anchor.get("href") or "")
            text = anchor.get_text(strip=True)
            if f"/{slug}/decreto-57-2008/03-directorio-de-empleados/" in href and text.isdigit():
                years.append(text)

        return EntityProbeResult(
            provider_id=PROVIDER_ID,
            provider_key=slug,
            name=name,
            region=region,
            active=bool(doc_items) or bool(years),
            http_status=resp.status_code,
            doc_count_current_year=len(doc_items),
            years_available=tuple(sorted(set(years), reverse=True)),
            portal_url=portal_url,
            base_url=base_url,
        )

    def discover_entities(self) -> list[EntityProbeResult]:
        results: list[EntityProbeResult] = []
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [
                pool.submit(self.probe_municipality, slug, name, dept)
                for slug, name, dept in CANDIDATE_MUNICIPALITIES
            ]
            for future in as_completed(futures):
                results.append(future.result())
        return results

    def build_entity(self, probe: EntityProbeResult) -> PublicEntity:
        return PublicEntity(
            entity_id=f"gt-muni-{probe.provider_key}",
            name=probe.name,
            country="GT",
            portal_url=probe.portal_url,
            provider_id=PROVIDER_ID,
            provider_key=probe.provider_key,
            base_url=probe.base_url,
        )
