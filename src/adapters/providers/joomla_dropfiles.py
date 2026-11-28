"""Adaptador de proveedor para portales municipales en Joomla + Dropfiles."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from src.adapters.providers.http_downloader import create_pooled_session, download_http_document
from src.domain.models import DiscoveredDocument, DownloadedDocument, PublicEntity
from src.domain.normalize import clean_whitespace, parse_period_text

PROVIDER_ID = "joomla_dropfiles"

NUMERAL_SLUGS: dict[str, str] = {
    "03": "03-directorio-de-empleados",
    "04": "04-remuneraciones",
    "07": "07-presupuesto",
    "08": "08-ejecucion-presupuestaria",
}

_YEAR_RE = re.compile(r"\b(20\d{2})\b")


def extract_year_from_label(label: str) -> int | None:
    """Extrae un año (20xx) de un título de carpeta Dropfiles si existe."""
    match = _YEAR_RE.search(label)
    return int(match.group(1)) if match else None


def infer_doc_category(label: str) -> str:
    """Infiere 'ingresos' o 'egresos' desde el nombre de una subcarpeta presupuestaria."""
    low = label.lower()
    if "ingreso" in low:
        return "ingresos"
    if "egreso" in low:
        return "egresos"
    return ""


def parse_dropfiles_categories(html: str) -> list[tuple[str, str]]:
    """Extrae pares `(cat_id, title)` de carpetas Dropfiles en una página HTML."""
    soup = BeautifulSoup(html, "html.parser")
    cats: list[tuple[str, str]] = []
    seen: set[str] = set()

    for anchor in soup.select("a.dropfilescategory[data-idcat]"):
        cat_id = str(anchor.get("data-idcat") or "").strip()
        if not cat_id or cat_id in seen:
            continue
        seen.add(cat_id)
        title = clean_whitespace(str(anchor.get("title") or anchor.get_text()))
        cats.append((cat_id, title))

    if not cats:
        for container in soup.select("[data-category]"):
            cat_id = str(container.get("data-category") or "").strip()
            if cat_id and cat_id.isdigit() and cat_id not in seen:
                seen.add(cat_id)
                cats.append((cat_id, ""))

    return cats


def parse_dropfiles_files_payload(
    payload: object,
    entity_id: str,
    numeral: str,
    base_url: str,
    fallback_year: int | None,
    doc_category: str = "",
) -> list[DiscoveredDocument]:
    """Convierte la respuesta JSON de `frontfiles` de Dropfiles en `DiscoveredDocument`."""
    if not isinstance(payload, dict):
        return []
    raw_files = payload.get("files")
    if not isinstance(raw_files, list):
        return []

    docs: list[DiscoveredDocument] = []
    for item in raw_files:
        if not isinstance(item, dict):
            continue
        link_raw = item.get("link") or item.get("remoteurl")
        if not isinstance(link_raw, str) or not link_raw.strip():
            continue
        source_url = urljoin(base_url, link_raw.strip())
        title_web = clean_whitespace(str(item.get("title") or ""))
        ext = str(item.get("ext") or "pdf").strip().lower() or "pdf"
        published_raw = item.get("modified_time") or item.get("created_time")
        published_at = str(published_raw).strip() if isinstance(published_raw, str) else None

        parsed_year, parsed_month, _ = parse_period_text(title_web, fallback_year=fallback_year)
        doc_year = parsed_year if parsed_year is not None else (fallback_year or 0)

        docs.append(
            DiscoveredDocument(
                entity_id=entity_id,
                provider_id=PROVIDER_ID,
                numeral=numeral,
                year=doc_year,
                month=parsed_month,
                title_web=title_web or Path(source_url).name,
                source_url=source_url,
                published_at=published_at or None,
                doc_category=doc_category,
                file_format=ext,
            )
        )
    return docs


class JoomlaDropfilesDocumentProvider:
    """Implementación de `DocumentProvider` para portales Joomla + Dropfiles."""

    def __init__(self, session: requests.Session | None = None) -> None:
        self._session = session or create_pooled_session(
            "LaInformacionPublica/0.1 (auditoria-ciudadana)"
        )

    @property
    def provider_id(self) -> str:
        return PROVIDER_ID

    @property
    def supported_numerals(self) -> frozenset[str]:
        return frozenset(NUMERAL_SLUGS.keys())

    def _fetch_json(self, url: str) -> object:
        resp = self._session.get(url, timeout=20)
        resp.raise_for_status()
        return resp.json()

    def _collect_category_docs(
        self,
        base_url: str,
        entity_id: str,
        numeral: str,
        cat_id: str,
        cat_title: str,
        target_years: set[int] | None,
        doc_category: str,
        depth: int,
    ) -> list[DiscoveredDocument]:
        folder_year = extract_year_from_label(cat_title)
        if target_years is not None and folder_year is not None and folder_year not in target_years:
            return []

        effective_cat = doc_category or infer_doc_category(cat_title)
        files_url = (
            f"{base_url.rstrip('/')}/index.php?option=com_dropfiles"
            f"&view=frontfiles&format=json&id={cat_id}"
        )
        docs = parse_dropfiles_files_payload(
            payload=self._fetch_json(files_url),
            entity_id=entity_id,
            numeral=numeral,
            base_url=base_url,
            fallback_year=folder_year,
            doc_category=effective_cat,
        )

        if depth < 2:
            subcats_url = (
                f"{base_url.rstrip('/')}/index.php?option=com_dropfiles"
                f"&view=frontcategories&format=json&id={cat_id}"
            )
            sub_payload = self._fetch_json(subcats_url)
            if isinstance(sub_payload, dict) and isinstance(sub_payload.get("categories"), list):
                for sub in sub_payload["categories"]:
                    if not isinstance(sub, dict):
                        continue
                    sub_id = str(sub.get("id") or "").strip()
                    sub_title = clean_whitespace(str(sub.get("title") or ""))
                    if not sub_id:
                        continue
                    docs.extend(
                        self._collect_category_docs(
                            base_url=base_url,
                            entity_id=entity_id,
                            numeral=numeral,
                            cat_id=sub_id,
                            cat_title=sub_title,
                            target_years=target_years,
                            doc_category=effective_cat,
                            depth=depth + 1,
                        )
                    )
        return docs

    def discover_documents(
        self,
        entity: PublicEntity,
        numeral: str,
        target_years: set[int] | None = None,
    ) -> list[DiscoveredDocument]:
        if numeral not in NUMERAL_SLUGS:
            msg = f"Numeral no soportado en {PROVIDER_ID}: {numeral!r}"
            raise ValueError(msg)

        base_url = entity.base_url.rstrip("/")
        numeral_url = f"{base_url}/index.php/{NUMERAL_SLUGS[numeral]}"
        resp = self._session.get(numeral_url, timeout=20)
        resp.raise_for_status()

        categories = parse_dropfiles_categories(resp.text)
        discovered: list[DiscoveredDocument] = []
        for cat_id, cat_title in categories:
            discovered.extend(
                self._collect_category_docs(
                    base_url=base_url,
                    entity_id=entity.entity_id,
                    numeral=numeral,
                    cat_id=cat_id,
                    cat_title=cat_title,
                    target_years=target_years,
                    doc_category="",
                    depth=0,
                )
            )

        if target_years is not None:
            return [d for d in discovered if d.year in target_years]
        return discovered

    def download_document(
        self,
        doc: DiscoveredDocument,
        dest_dir: Path,
        force: bool = False,
    ) -> DownloadedDocument:
        return download_http_document(self._session, doc, dest_dir=dest_dir, force=force)
