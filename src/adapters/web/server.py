"""Servidor HTTP local y API JSON para visualizar datos LAIP."""

from __future__ import annotations

import argparse
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from src.adapters.persistence.db import init_db
from src.adapters.persistence.queries.audit import query_audit_findings
from src.adapters.persistence.queries.budget import query_budget_overview
from src.adapters.persistence.queries.budget_detail import (
    query_budget_entries,
    query_budget_program_detail,
)
from src.adapters.persistence.queries.core import (
    query_documents,
    query_employees,
    query_entities,
    query_org_units,
    query_summary,
    query_turnover,
)
from src.adapters.persistence.queries.coverage import query_national_coverage
from src.adapters.persistence.queries.remun import (
    query_person_profile,
    query_remuneration_summary,
    query_remunerations,
)
from src.domain.settings import DB_PATH, WEB_DIR

CONTENT_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
}


def resolve_asset(url_path: str, web_dir: Path = WEB_DIR) -> tuple[Path, str] | None:
    """Resuelve una ruta URL a un archivo estático ubicado directamente en `web_dir`.

    Solo sirve `.html`, `.css` y `.js`. Rechaza subdirectorios, archivos ocultos
    y cualquier ruta que resuelva fuera de `web_dir`.
    """
    name = "index.html" if url_path == "/" else url_path.removeprefix("/")
    if not name or name.startswith(".") or "/" in name or "\\" in name:
        return None
    content_type = CONTENT_TYPES.get(Path(name).suffix)
    if content_type is None:
        return None
    root = web_dir.resolve()
    candidate = (root / name).resolve()
    if candidate.parent != root or not candidate.is_file():
        return None
    return candidate, content_type


class LaipRequestHandler(BaseHTTPRequestHandler):
    """Manejador HTTP para archivos estáticos y endpoints JSON."""

    db_path: Path = DB_PATH

    def _send_json(self, payload: object, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_asset(self, asset_path: Path, content_type: str) -> None:
        content = asset_path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self) -> None:
        """Atiende archivos estáticos y las rutas `/api/*`."""
        parsed = urlparse(self.path)
        if not parsed.path.startswith("/api/"):
            asset = resolve_asset(parsed.path)
            if asset is None:
                self._send_json({"error": "Ruta no encontrada"}, HTTPStatus.NOT_FOUND)
                return
            self._send_asset(*asset)
            return

        params = parse_qs(parsed.query)
        entity_id = params.get("entity_id", ["gt-muni-quetzaltenango"])[0]
        conn = init_db(self.db_path)
        try:
            if parsed.path == "/api/entities":
                self._send_json({"items": query_entities(conn)})
            elif parsed.path == "/api/coverage":
                self._send_json(query_national_coverage(conn))
            elif parsed.path == "/api/summary":
                self._send_json(query_summary(conn, entity_id))
            elif parsed.path == "/api/employees":
                period = params.get("period", [None])[0]
                org_raw = params.get("org_unit_id", [None])[0]
                org_unit_id = int(org_raw) if org_raw and org_raw.isdigit() else None
                search = params.get("q", [""])[0]
                limit = min(200, max(1, int(params.get("limit", ["50"])[0])))
                offset = max(0, int(params.get("offset", ["0"])[0]))
                self._send_json(
                    query_employees(conn, entity_id, period, org_unit_id, search, limit, offset)
                )
            elif parsed.path == "/api/org-units":
                period = params.get("period", [None])[0]
                self._send_json(query_org_units(conn, entity_id, period))
            elif parsed.path == "/api/turnover":
                from_period = params.get("from_period", [""])[0]
                to_period = params.get("to_period", [""])[0]
                if not from_period or not to_period:
                    self._send_json(
                        {"error": "Se requieren from_period y to_period"},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
                self._send_json(query_turnover(conn, entity_id, from_period, to_period))
            elif parsed.path == "/api/documents":
                self._send_json(query_documents(conn, entity_id))
            elif parsed.path == "/api/remunerations/summary":
                period = params.get("period", [None])[0]
                self._send_json(query_remuneration_summary(conn, entity_id, period))
            elif parsed.path == "/api/remunerations":
                period = params.get("period", [None])[0]
                renglon = params.get("renglon", [""])[0]
                record_type = params.get("record_type", [""])[0]
                search = params.get("q", [""])[0]
                limit = min(200, max(1, int(params.get("limit", ["50"])[0])))
                offset = max(0, int(params.get("offset", ["0"])[0]))
                self._send_json(
                    query_remunerations(
                        conn, entity_id, period, renglon, record_type, search, limit, offset
                    )
                )
            elif parsed.path == "/api/audit-findings":
                finding_type = params.get("finding_type", [""])[0]
                numeral = params.get("numeral", [""])[0]
                period = params.get("period", [""])[0]
                limit = min(200, max(1, int(params.get("limit", ["50"])[0])))
                offset = max(0, int(params.get("offset", ["0"])[0]))
                self._send_json(
                    query_audit_findings(
                        conn, entity_id, finding_type, numeral, period, limit, offset
                    )
                )
            elif parsed.path == "/api/person":
                pid_raw = params.get("person_id", [""])[0]
                if not pid_raw.isdigit():
                    self._send_json(
                        {"error": "Se requiere person_id numérico"},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
                self._send_json(query_person_profile(conn, entity_id, int(pid_raw)))
            elif parsed.path == "/api/budget/overview":
                yr_raw = params.get("year", [""])[0]
                year = int(yr_raw) if yr_raw.isdigit() else None
                exclude_eemq = params.get("exclude_eemq", ["0"])[0] in {"1", "true"}
                self._send_json(query_budget_overview(conn, entity_id, year, exclude_eemq))
            elif parsed.path == "/api/budget/entries":
                yr_raw = params.get("year", ["2026"])[0]
                year = int(yr_raw) if yr_raw.isdigit() else 2026
                flow_type = params.get("flow_type", ["egresos"])[0]
                spending_class = params.get("spending_class", [""])[0]
                expense_group = params.get("group", [""])[0]
                search = params.get("q", [""])[0]
                limit = min(200, max(1, int(params.get("limit", ["50"])[0])))
                offset = max(0, int(params.get("offset", ["0"])[0]))
                exclude_eemq = params.get("exclude_eemq", ["0"])[0] in {"1", "true"}
                self._send_json(
                    query_budget_entries(
                        conn,
                        entity_id,
                        year,
                        flow_type,
                        spending_class,
                        expense_group,
                        search,
                        limit,
                        offset,
                        exclude_eemq,
                    )
                )
            elif parsed.path == "/api/budget/program-detail":
                yr_raw = params.get("year", ["2026"])[0]
                year = int(yr_raw) if yr_raw.isdigit() else 2026
                program_code = params.get("program_code", [""])[0]
                exclude_eemq = params.get("exclude_eemq", ["0"])[0] in {"1", "true"}
                self._send_json(
                    query_budget_program_detail(conn, entity_id, year, program_code, exclude_eemq)
                )
            else:
                self._send_json({"error": "Ruta no encontrada"}, HTTPStatus.NOT_FOUND)
        finally:
            conn.close()


def parse_args() -> argparse.Namespace:
    """Procesa argumentos CLI del servidor web."""
    parser = argparse.ArgumentParser(description="Portal local LAIP")
    parser.add_argument("--host", default="127.0.0.1", help="Host de escucha")
    parser.add_argument("--port", type=int, default=8000, help="Puerto HTTP")
    return parser.parse_args()


def main() -> None:
    """Inicia el servidor HTTP local."""
    args = parse_args()
    init_db(DB_PATH).close()
    server = ThreadingHTTPServer((args.host, args.port), LaipRequestHandler)
    print(f"Portal ciudadano activo en http://{args.host}:{args.port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
