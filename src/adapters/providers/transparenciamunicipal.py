"""Adaptador para transparenciamunicipal.org (directorio y clasificación multi-plataforma)."""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from src.adapters.providers.http_downloader import download_http_document
from src.adapters.providers.joomla_dropfiles import PROVIDER_ID as JOOMLA_PROVIDER_ID
from src.adapters.providers.muniportales import PROVIDER_ID as MUNIPORTALES_PROVIDER_ID
from src.domain.models import (
    DiscoveredDocument,
    DownloadedDocument,
    EntityProbeResult,
    PublicEntity,
)
from src.domain.normalize import clean_whitespace, normalize_text, parse_period_text

PROVIDER_ID = "transparenciamunicipal"
BASE_DIRECTORY_URL = "https://transparenciamunicipal.org/"

SUPPORTED_NUMERALS: frozenset[str] = frozenset({"03", "04", "07", "08"})

_PDF_EXT_RE = re.compile(r"\.(pdf|xlsx?|csv)(?:$|\?)", re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(20\d{2})\b")


def extract_document_links(
    html: str,
    entity_id: str,
    numeral: str,
    base_url: str,
    target_years: set[int] | None = None,
) -> list[DiscoveredDocument]:
    """Extrae enlaces de documentos (PDF/Excel/CSV) desde una página HTML genérica."""
    soup = BeautifulSoup(html, "html.parser")
    docs: list[DiscoveredDocument] = []
    seen_urls: set[str] = set()

    for anchor in soup.find_all("a", href=True):
        href_raw = anchor.get("href")
        if not isinstance(href_raw, str) or not href_raw.strip():
            continue
        source_url = urljoin(base_url, href_raw.strip())
        ext_match = _PDF_EXT_RE.search(source_url)
        if not ext_match or source_url in seen_urls:
            continue
        seen_urls.add(source_url)

        title_web = clean_whitespace(anchor.get_text()) or Path(urlparse(source_url).path).name
        parsed_year, parsed_month, _ = parse_period_text(title_web, fallback_year=None)
        if parsed_year is None:
            url_year_match = _YEAR_RE.search(source_url)
            parsed_year = int(url_year_match.group(1)) if url_year_match else 0

        if target_years is not None and parsed_year not in target_years:
            continue

        docs.append(
            DiscoveredDocument(
                entity_id=entity_id,
                provider_id=PROVIDER_ID,
                numeral=numeral,
                year=parsed_year,
                month=parsed_month,
                title_web=title_web,
                source_url=source_url,
                published_at=None,
                file_format=ext_match.group(1).lower(),
            )
        )
    return docs


def parse_directory_cards(html: str) -> list[tuple[str, str, str]]:
    """Extrae `(name, department, portal_url)` desde las tarjetas de transparenciamunicipal.org."""
    soup = BeautifulSoup(html, "html.parser")
    entries: list[tuple[str, str, str]] = []
    seen_urls: set[str] = set()

    for card in soup.select("article.muni-card"):
        name_el = card.select_one("h3")
        dept_el = card.select_one(".department-badge")
        link_el = card.select_one("a.card-action[href]")
        if name_el is None or link_el is None:
            continue
        href = str(link_el.get("href") or "").strip()
        if not href.startswith("http") or href in seen_urls:
            continue
        seen_urls.add(href)
        name = clean_whitespace(name_el.get_text())
        dept = clean_whitespace(dept_el.get_text()) if dept_el else "Guatemala"
        if name:
            entries.append((name, dept, href.rstrip("/") + "/"))
    return entries


def classify_portal_html(html: str, final_url: str) -> tuple[str, str]:
    """Detecta `(provider_id, base_url)` a partir del HTML del portal municipal."""
    low = html.lower()
    clean_url = final_url.rstrip("/") + "/"
    if "muniportales.org" in low or "decreto-57-2008" in low:
        host = urlparse(clean_url).netloc.lower().removeprefix("www.")
        slug = host.split(".")[0].removeprefix("muni")
        if slug == "xela":
            slug = "quetzaltenango"
        return (MUNIPORTALES_PROVIDER_ID, f"https://muniportales.org/{slug}/decreto-57-2008/")
    if (
        "index.php/transparencia/informacion-publica-de-oficio" in low
        or "com_dropfiles" in low
        or "joomla" in low
    ):
        return (JOOMLA_PROVIDER_ID, clean_url)
    return (PROVIDER_ID, clean_url)


class TransparenciaMunicipalDocumentProvider:
    """Implementación genérica de `DocumentProvider` para portales HTML/WordPress."""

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
        return SUPPORTED_NUMERALS

    def discover_documents(
        self,
        entity: PublicEntity,
        numeral: str,
        target_years: set[int] | None = None,
    ) -> list[DiscoveredDocument]:
        if numeral not in SUPPORTED_NUMERALS:
            msg = f"Numeral no soportado en {PROVIDER_ID}: {numeral!r}"
            raise ValueError(msg)

        resp = self._session.get(entity.base_url, timeout=30)
        resp.raise_for_status()
        return extract_document_links(
            html=resp.text,
            entity_id=entity.entity_id,
            numeral=numeral,
            base_url=entity.base_url,
            target_years=target_years,
        )

    def download_document(
        self,
        doc: DiscoveredDocument,
        dest_dir: Path,
        force: bool = False,
    ) -> DownloadedDocument:
        return download_http_document(self._session, doc, dest_dir=dest_dir, force=force)


class TransparenciaMunicipalDiscoveryProvider:
    """Descubre y clasifica los portales municipales listados en transparenciamunicipal.org."""

    def __init__(self, session: requests.Session | None = None) -> None:
        self._session = session or requests.Session()
        self._session.headers.setdefault("User-Agent", "LaInformacionPublica/0.1 (descubrimiento)")

    @property
    def provider_id(self) -> str:
        return PROVIDER_ID

    def _probe_portal(self, name: str, region: str, portal_url: str) -> EntityProbeResult:
        key = re.sub(r"[^a-z0-9]+", "-", normalize_text(name).lower()).strip("-")
        try:
            resp = requests.get(
                portal_url,
                timeout=12,
                headers={"User-Agent": "LaInformacionPublica/0.1 (descubrimiento)"},
            )
        except requests.RequestException:
            return EntityProbeResult(
                provider_id=PROVIDER_ID,
                provider_key=key,
                name=f"Municipalidad de {name}",
                region=region,
                active=False,
                http_status=0,
                doc_count_current_year=0,
                years_available=(),
                portal_url=portal_url,
                base_url=portal_url,
            )

        if resp.status_code != 200:
            return EntityProbeResult(
                provider_id=PROVIDER_ID,
                provider_key=key,
                name=f"Municipalidad de {name}",
                region=region,
                active=False,
                http_status=resp.status_code,
                doc_count_current_year=0,
                years_available=(),
                portal_url=portal_url,
                base_url=portal_url,
            )

        detected_provider, base_url = classify_portal_html(resp.text, resp.url)
        return EntityProbeResult(
            provider_id=detected_provider,
            provider_key=key,
            name=f"Municipalidad de {name}",
            region=region,
            active=True,
            http_status=resp.status_code,
            doc_count_current_year=0,
            years_available=(),
            portal_url=resp.url,
            base_url=base_url,
        )

    def discover_entities(self) -> list[EntityProbeResult]:
        resp = self._session.get(BASE_DIRECTORY_URL, timeout=20)
        resp.raise_for_status()
        cards = parse_directory_cards(resp.text)

        results: list[EntityProbeResult] = []
        with ThreadPoolExecutor(max_workers=12) as pool:
            futures = [
                pool.submit(self._probe_portal, name, dept, url) for name, dept, url in cards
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
            provider_id=probe.provider_id,
            provider_key=probe.provider_key,
            base_url=probe.base_url,
        )
