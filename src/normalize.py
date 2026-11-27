"""Utilidades de normalización de texto, nombres, montos y períodos."""

from __future__ import annotations

import re
import unicodedata

MONTH_MAP: dict[str, int] = {
    "ENERO": 1,
    "ENE": 1,
    "FEBRERO": 2,
    "FEB": 2,
    "MARZO": 3,
    "MAR": 3,
    "ABRIL": 4,
    "ABR": 4,
    "MAYO": 5,
    "MAY": 5,
    "JUNIO": 6,
    "JUN": 6,
    "JULIO": 7,
    "JUL": 7,
    "AGOSTO": 8,
    "AGO": 8,
    "SEPTIEMBRE": 9,
    "SETIEMBRE": 9,
    "SEPT": 9,
    "SEP": 9,
    "OCTUBRE": 10,
    "OCT": 10,
    "NOVIEMBRE": 11,
    "NOV": 11,
    "DICIEMBRE": 12,
    "DIC": 12,
}

_WHITESPACE_RE = re.compile(r"\s+")
_YEAR_RE = re.compile(r"\b(20\d{2}|2,\d{3})\b")
_NUM_TOKEN_RE = re.compile(r"-?\d[\d.,]*")


def clean_whitespace(text: str | None) -> str:
    """Colapsa saltos de línea y espacios múltiples en un solo espacio."""
    if not text:
        return ""
    return _WHITESPACE_RE.sub(" ", text).strip()


def strip_accents(text: str) -> str:
    """Elimina signos diacríticos manteniendo caracteres base."""
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in normalized if not unicodedata.combining(ch))


def normalize_text(text: str | None) -> str:
    """Normaliza texto en mayúsculas, sin tildes y con espacios colapsados."""
    cleaned = clean_whitespace(text)
    if not cleaned:
        return ""
    return strip_accents(cleaned).upper()


def normalize_person_name(text: str | None) -> str:
    """Normaliza nombres en orden canónico 'NOMBRES APELLIDOS' sin tildes."""
    norm = normalize_text(text)
    if not norm:
        return ""
    if norm.count(",") == 1:
        surnames, given_names = (part.strip(" .,;") for part in norm.split(",", 1))
        if surnames and given_names:
            norm = f"{given_names} {surnames}"
    else:
        norm = norm.replace(",", " ")
    tokens = [tok.strip(".,;") for tok in norm.split()]
    return " ".join(tok for tok in tokens if tok)


def is_valid_person_name(normalized_name: str) -> bool:
    """Valida que el nombre normalizado contenga al menos dos letras reales."""
    alpha_count = sum(1 for ch in normalized_name if ch.isalpha())
    return alpha_count >= 2


def normalize_renglon(raw: str | None) -> str:
    """Normaliza códigos de renglón presupuestario (ej. 'O22' o '22' -> '022')."""
    norm = normalize_text(raw).replace(" ", "")
    if not norm:
        return "SIN RENGLON"
    if all(ch in "0123456789O" for ch in norm):
        digits = norm.replace("O", "0")
        return digits.zfill(3) if len(digits) < 3 else digits
    return norm


def parse_gtq_amount(raw: str | None) -> float:
    """Convierte montos en formato GT/US ('Q 131,894.02') o europeo ('Q 9.017,00') a float."""
    norm = normalize_text(raw)
    if not norm or norm in {"N/A", "NA", "-", "--", "*"}:
        return 0.0
    compact = norm.replace("Q", "").replace(" ", "")
    match = _NUM_TOKEN_RE.search(compact)
    if not match:
        return 0.0
    token = match.group(0).rstrip(".,")
    if "," in token and "." in token:
        if token.rfind(",") > token.rfind("."):
            token = token.replace(".", "").replace(",", ".")
        else:
            token = token.replace(",", "")
    elif "," in token:
        if token.count(",") == 1 and len(token.split(",")[1]) in {1, 2}:
            token = token.replace(",", ".")
        else:
            token = token.replace(",", "")
    return round(float(token), 2)


def parse_period_text(
    text: str | None,
    fallback_year: int | None = None,
) -> tuple[int | None, int | None, str | None]:
    """Extrae (year, month, 'YYYY-MM') desde textos en español como 'OCTUBRE 2026'."""
    norm = normalize_text(text)
    if not norm:
        return (fallback_year, None, None)

    found_month: int | None = None
    for name, number in MONTH_MAP.items():
        if re.search(rf"\b{name}\b", norm):
            found_month = number
            break

    found_year: int | None = fallback_year
    year_match = _YEAR_RE.search(norm)
    if year_match:
        found_year = int(year_match.group(1).replace(",", ""))

    period: str | None = None
    if found_year is not None and found_month is not None:
        period = f"{found_year:04d}-{found_month:02d}"

    return (found_year, found_month, period)
