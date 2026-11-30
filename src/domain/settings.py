"""Configuración multi-entidad y rutas del proyecto."""

from __future__ import annotations

import os
from pathlib import Path

from src.domain.models import PublicEntity

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
DB_PATH = DATA_DIR / "laip.db"
WEB_DIR = PROJECT_ROOT / "web"


def load_dotenv_if_present(env_path: Path = PROJECT_ROOT / ".env") -> None:
    """Carga variables desde `.env` en `os.environ` sin sobrescribir las ya definidas."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        clean_key = key.strip()
        clean_val = val.strip().strip("'\"")
        if clean_key:
            os.environ.setdefault(clean_key, clean_val)


# Alias de compatibilidad hacia atrás; preferir `PublicEntity` en código nuevo.
EntityConfig = PublicEntity


ENTITIES: dict[str, PublicEntity] = {
    "gt-muni-quetzaltenango": PublicEntity(
        entity_id="gt-muni-quetzaltenango",
        name="Municipalidad de Quetzaltenango",
        country="GT",
        portal_url="https://munixela.laip.gt/",
        provider_id="muniportales",
        provider_key="quetzaltenango",
        base_url="https://muniportales.org/quetzaltenango/decreto-57-2008/",
    ),
}


def get_entity(entity_id: str) -> PublicEntity:
    """Devuelve la configuración de una entidad registrada."""
    if entity_id not in ENTITIES:
        known = ", ".join(sorted(ENTITIES))
        msg = f"Entidad desconocida: {entity_id!r}. Registradas: {known}"
        raise KeyError(msg)
    return ENTITIES[entity_id]


RENGLON_LABELS: dict[str, str] = {
    "011": "Personal permanente (plaza fija)",
    "021": "Personal supernumerario (temporal en plaza)",
    "022": "Personal por contrato (temporal)",
    "029": "Otras remuneraciones de personal temporal (servicios técnicos/prof.)",
    "031": "Jornales (planilla por día/obra)",
    "035": "Retribuciones a destajo",
    "061": "Dietas",
    "062": "Dietas para cargos representativos (Concejo Municipal)",
    "181": "Estudios, investigaciones y proyectos de factibilidad",
    "182": "Servicios médico-sanitarios",
    "183": "Servicios jurídicos",
    "184": "Servicios económicos, financieros, contables y de auditoría",
    "185": "Servicios de capacitación",
    "186": "Servicios de informática y sistemas computarizados",
    "187": "Servicios por actuaciones artísticas y deportivas",
    "188": "Servicios de ingeniería, arquitectura y supervisión de obras",
    "189": "Otros estudios y/o servicios técnicos o profesionales",
    "SIN RENGLON": "Dietas del Concejo / Sin renglón especificado",
}


def get_renglon_label(code: str) -> str:
    """Devuelve la descripción amigable de un renglón presupuestario."""
    return RENGLON_LABELS.get(code, f"Renglón {code}")
