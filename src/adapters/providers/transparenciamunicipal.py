"""Adaptador de proveedor para transparenciamunicipal.org (Directorio Municipal de Guatemala)."""

from __future__ import annotations

import re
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
    """Extrae enlaces de documentos (PDF/Excel/CSV) desde una página de transparenciamunicipal."""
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


class TransparenciaMunicipalDocumentProvider:
    """Implementación de `DocumentProvider` para portales enlazados desde transparenciamunicipal."""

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
    """Implementación de `EntityDiscoveryProvider` para el directorio transparenciamunicipal.org."""

    def __init__(self, session: requests.Session | None = None) -> None:
        self._session = session or requests.Session()
        self._session.headers.setdefault("User-Agent", "LaInformacionPublica/0.1 (descubrimiento)")

    @property
    def provider_id(self) -> str:
        return PROVIDER_ID

    def discover_entities(self) -> list[EntityProbeResult]:
        resp = self._session.get(BASE_DIRECTORY_URL, timeout=30)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        results: list[EntityProbeResult] = []
        seen_keys: set[str] = set()
        for anchor in soup.find_all("a", href=True):
            href_raw = anchor.get("href")
            if not isinstance(href_raw, str) or not href_raw.strip():
                continue
            full_url = urljoin(BASE_DIRECTORY_URL, href_raw.strip())
            parsed = urlparse(full_url)
            if (
                parsed.scheme not in {"http", "https"}
                or parsed.netloc == urlparse(BASE_DIRECTORY_URL).netloc
            ):
                continue

            name = clean_whitespace(anchor.get_text())
            if not name:
                continue
            key = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
            if not key or key in seen_keys:
                continue
            seen_keys.add(key)

            results.append(
                EntityProbeResult(
                    provider_id=PROVIDER_ID,
                    provider_key=key,
                    name=name,
                    region="Guatemala",
                    active=True,
                    http_status=resp.status_code,
                    doc_count_current_year=0,
                    years_available=(),
                    portal_url=full_url,
                    base_url=full_url,
                )
            )
        return results

    def build_entity(self, probe: EntityProbeResult) -> PublicEntity:
        return PublicEntity(
            entity_id=f"gt-tm-{probe.provider_key}",
            name=probe.name,
            country="GT",
            portal_url=probe.portal_url,
            provider_id=PROVIDER_ID,
            provider_key=probe.provider_key,
            base_url=probe.base_url,
        )
