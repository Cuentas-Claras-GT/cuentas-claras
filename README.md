# La Información Pública

Base de datos estructurada, auditable y portal de transparencia ciudadana construido a partir de información pública oficial de municipalidades de Guatemala.

El proyecto aplica el **Decreto 57-2008 — Ley de Acceso a la Información Pública (LAIP)**. El caso piloto es la **Municipalidad de Quetzaltenango** (`munixela.laip.gt` / `muniportales.org`).

El objetivo no es acumular PDFs. El objetivo es organizar la información en datos cruzables para que cualquier ciudadano pueda evaluar la gestión de su municipalidad con datos verificables.

---

## Principios

- **Trazabilidad total:** cada dato extraído conserva `document_id`, `source_url`, `sha256`, `captured_at` y `page_number`. El ciudadano siempre puede llegar al PDF oficial que respalda el dato.
- **Evidencia inmutable:** cada descarga registra su hash SHA-256. Si la entidad reemplaza o borra un archivo, el sistema conserva el historial.
- **Cero especulación:** el sistema expone hechos y cruces objetivos. No emite acusaciones ni juicios de valor.
- **Multi-entidad:** toda tabla y ruta incluye `entity_id` (por ejemplo, `gt-muni-quetzaltenango`).
- **Extracción determinística primero:** `pdfplumber` para PDFs con texto nativo. OCR con IA solo para PDFs escaneados, con validación aritmética.
- **Auditoría del portal:** el sistema registra enlaces rotos, numerales vacíos y retrasos de publicación.

Consulte [AGENTS.md](AGENTS.md) para la versión completa de los principios y las convenciones de ingeniería.

## Numerales cubiertos

| Tier | Numerales LAIP | Estado |
|------|----------------|--------|
| 1 | `03` Directorio de empleados, `04` Remuneraciones, `07` Presupuesto, `08` Ejecución presupuestaria | Parsers determinísticos implementados |
| 2 | `11`, `12`, `18`, `20`, `22`, `23` | Planificado |
| 3 | Resto de numerales | Solo monitoreo de cumplimiento |

## Arquitectura

El sistema tiene tres capas desacopladas:

1. **Ingesta y evidencia** — `src/crawler.py`, `src/discover.py`. Descubre y descarga documentos por entidad, numeral y año. La descarga es idempotente por `sha256`.
2. **Extracción y modelo relacional** — `src/parsers/`, `src/db.py`, `src/db_schema.py`. Extrae filas a SQLite y conserva los campos crudos junto a los normalizados.
3. **Cruces y portal ciudadano** — `src/queries*.py`, `src/audit.py`, `src/web.py`, `web/`. Expone una API JSON y un portal web estático.

```
muniportales.org ──► crawler ──► data/raw/ (PDFs + SHA-256)
                                     │
                                     ▼
                         parsers 03/04/07/08 (+ OCR opcional)
                                     │
                                     ▼
                     data/laip.db (SQLite) ──► audit ──► audit_findings
                                     │
                                     ▼
                         src/web.py (API JSON) ──► web/ (portal)
```

### Estructura del repositorio

```
src/
  config.py              Entidades registradas, rutas y catálogo de renglones
  crawler.py             Crawler idempotente de documentos LAIP
  discover.py            Descubridor de municipalidades en muniportales.org
  sync_all.py            Orquestador: crawl, parsing, reconciliación y auditoría
  parsers/               Parsers determinísticos por numeral (03, 04, 07, 08)
  normalize.py           Normalización de nombres, montos y períodos
  db.py, db_schema.py    Esquema SQLite y reconciliación de personas
  audit.py               Detección determinística de incoherencias
  queries*.py            Consultas SQL para la API
  web.py                 Servidor HTTP local y API JSON
  ocr_gemini.py          OCR página por página con Gemini (PDFs escaneados)
  verify_ocr.py          Verificación de resultados OCR
web/                     Portal ciudadano (HTML, CSS y JS sin framework)
docs/adr/                Registros de decisiones de arquitectura
scripts/                 Herramientas de calidad (límite de líneas)
data/                    PDFs y base de datos local (no versionado)
```

## Requisitos

- Python 3.12 o superior
- [`uv`](https://docs.astral.sh/uv/) para entornos y dependencias

No use `pip` directo ni instale paquetes de forma global.

## Instalación

```bash
uv sync
```

## Uso

### Sincronizar todas las entidades

Este comando descarga los numerales 03, 04, 07 y 08. Después ejecuta los parsers, la reconciliación de personas y la auditoría.

```bash
uv run python -m src.sync_all
```

Opciones:

- `--entities gt-muni-quetzaltenango` — IDs de entidad separados por coma. Vacío equivale a todas.
- `--years 2025,2026` — años separados por coma. Vacío equivale a todos.
- `--limit 10` — máximo de PDFs por numeral.

### Ejecutar el crawler para un solo numeral

```bash
uv run python -m src.crawler --entity gt-muni-quetzaltenango --numeral 04 --years 2026
```

Use `--force` para forzar la re-descarga de archivos.

### Descubrir otras municipalidades

```bash
uv run python -m src.discover
```

Use `--register` para registrar las municipalidades activas en `data/laip.db`.

### Ejecutar la auditoría

```bash
uv run python -m src.audit --entity gt-muni-quetzaltenango
```

### Iniciar el portal ciudadano

```bash
uv run python -m src.web --port 8000
```

Después abra `http://127.0.0.1:8000`. El portal incluye estas páginas:

- **Inicio** — resumen de la entidad y cumplimiento de publicación.
- **Personal** — directorio de empleados, rotación y ficha de persona.
- **Salarios** — remuneraciones y dietas por período y renglón.
- **Presupuesto** — presupuesto asignado frente a ejecución real por programa.
- **Transparencia** — incoherencias y defectos detectados en el portal oficial.
- **Glosario** — términos LAIP, renglones y conceptos presupuestarios.

#### Capturas

Las capturas muestran datos reales de la Municipalidad de Quetzaltenango.

| Inicio | Personal |
|--------|----------|
| ![Página de inicio](docs/screenshots/index.png) | ![Personal](docs/screenshots/personal.png) |

| Salarios | Presupuesto |
|----------|-------------|
| ![Salarios](docs/screenshots/salarios.png) | ![Presupuesto](docs/screenshots/presupuesto.png) |

| Transparencia |
|---------------|
| ![Transparencia](docs/screenshots/transparencia.png) |

### OCR para PDFs escaneados (opcional)

El OCR usa la API de Gemini. Defina la clave en una variable de entorno antes de ejecutarlo:

```bash
export GEMINI_API_KEY=<su-clave>
```

```bash
uv run python -m src.ocr_gemini --entity gt-muni-quetzaltenango --numeral 03 --limit 5
```

La variable `GEMINI_OCR_MODEL` cambia el modelo. El valor por defecto es `gemini-2.5-flash`. Para verificar resultados OCR, use `uv run python -m src.verify_ocr`.

## Agregar una entidad

1. Agregue una entrada `EntityConfig` en `ENTITIES` dentro de [src/config.py](src/config.py).
2. Ejecute `uv run python -m src.sync_all --entities <entity_id>`.

Las municipalidades de `muniportales.org` comparten estructura, por lo que no es necesario cambiar el modelo de datos.

## Calidad de código

```bash
make check
```

Este comando ejecuta `ruff check`, `ruff format --check`, `mypy --strict` y el control de límite de 500 líneas por archivo.

```bash
make format
```

Este comando aplica el formato y las correcciones automáticas de `ruff`.

## Decisiones de arquitectura

- [ADR-0001 — Detección de cláusulas atípicas en contratos públicos](docs/adr/0001-analisis-clausulas-atipicas-contratos.md)
- [ADR-0002 — Verificación de OCR con Gemini](docs/adr/0002-verificacion-ocr-gemini-decision.md)

## Aviso

Este proyecto reorganiza información pública oficial. Los cruces que presenta son hechos verificables contra el documento fuente. No constituyen acusaciones de ninguna clase.
