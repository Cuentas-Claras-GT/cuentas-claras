"""Utilidad compartida para descarga idempotente por HTTP y cálculo de SHA-256."""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter

from src.domain.models import DiscoveredDocument, DownloadedDocument


def create_pooled_session(user_agent: str, pool_size: int = 20) -> requests.Session:
    """Crea una sesión HTTP con pool de conexiones reutilizables (keep-alive)."""
    session = requests.Session()
    adapter = HTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    session.headers.update({"User-Agent": user_agent})
    return session


def compute_sha256(file_path: Path) -> str:
    """Calcula el hash SHA-256 de un archivo local."""
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_http_document(
    session: requests.Session,
    doc: DiscoveredDocument,
    dest_dir: Path,
    force: bool = False,
) -> DownloadedDocument:
    """Descarga un documento por HTTP de forma idempotente y devuelve su evidencia."""
    filename = Path(urlparse(doc.source_url).path).name or f"documento.{doc.file_format}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / filename

    if dest_path.exists() and not force:
        return DownloadedDocument(
            document=doc,
            local_path=dest_path,
            sha256=compute_sha256(dest_path),
            file_size_bytes=dest_path.stat().st_size,
            http_status=200,
        )

    resp = session.get(doc.source_url, timeout=60)
    http_status = resp.status_code
    resp.raise_for_status()

    tmp_path = dest_path.with_name(f"{dest_path.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp_path.write_bytes(resp.content)
    tmp_path.replace(dest_path)

    return DownloadedDocument(
        document=doc,
        local_path=dest_path,
        sha256=compute_sha256(dest_path),
        file_size_bytes=dest_path.stat().st_size,
        http_status=http_status,
    )
