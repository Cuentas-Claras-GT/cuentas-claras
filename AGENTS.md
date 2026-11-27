# AGENTS.md — La Información Pública

## 1. Propósito del Proyecto

Construir una base de datos estructurada, auditable y un portal de transparencia ciudadana a partir de información pública oficial de gobiernos y municipalidades (iniciando con Guatemala bajo el **Decreto 57-2008 / Ley de Acceso a la Información Pública - LAIP**, caso piloto: **Municipalidad de Quetzaltenango**, `munixela.laip.gt` / `muniportales.org`).

El objetivo final no es acumular PDFs, sino **organizar la data de forma estructurada y cruzable** para que cualquier ciudadano pueda evaluar objetivamente la gestión de su municipalidad y su alcalde con datos reales y verificables.

---

## 2. Principios Rectores (Obligatorios)

1. **Trazabilidad total a la fuente oficial**
   - Ningún dato extraído (salario, puesto, partida presupuestaria, ejecución, contrato o anomalía) existe sin referencia directa a su documento origen: `document_id`, `source_url`, `sha256`, `captured_at` y `page_number` (cuando aplique).
   - El ciudadano siempre debe poder hacer clic en un dato y ver el PDF oficial exacto que lo respalda.

2. **Evidencia inmutable**
   - Todo documento descargado se registra con su hash `SHA-256`, tamaño, fecha de publicación declarada en el portal y fecha real de captura.
   - Si una entidad borra, reemplaza o altera un archivo posteriormente, el sistema conserva el historial de versiones y registra el cambio.

3. **Rigor factual y cero especulación**
   - El sistema expone **hechos y cruces objetivos**, nunca acusaciones ni juicios de valor.
   - No afirmar parentesco, nepotismo o corrupción a partir de coincidencias parciales (por ejemplo, apellidos repetidos).
   - Lo que sí se documenta con precisión son cruces verificables: rotación de personal en cambios de gobierno, cohortes de ingreso/salida por fecha y dependencia, cambios de renglón (`011`, `022`, `029`), evolución salarial, ejecución presupuestaria real y cruces exactos de nombres entre funcionarios y proveedores.

4. **Priorización por impacto ciudadano**
   - No procesar los 29 numerales de la LAIP por igual desde el inicio.
   - **Tier 1 (Foco inicial):**
     - `03` Directorio de empleados
     - `04` Remuneraciones (planillas y dietas)
     - `07` Presupuesto
     - `08` Ejecución presupuestaria (ingresos y egresos)
   - **Tier 2 (Expansión inmediata):**
     - `11` Contrataciones NPG, `12` Viajes, `18` Listado de obras, `20` Cotizaciones y licitaciones, `22` Compras directas, `23` Auditorías.
   - **Tier 3 (Solo monitoreo de cumplimiento):**
     - Resto de numerales: se audita si están publicados y actualizados, sin invertir extracción profunda al inicio.

5. **Diseño multi-entidad y estándar LAIP**
   - Toda tabla y ruta de almacenamiento debe incluir `entity_id` (ej. `gt-muni-quetzaltenango`) y el esquema de numerales del Decreto 57-2008.
   - El código debe estar preparado para incorporar otras municipalidades (especialmente las alojadas en `muniportales.org`) mediante configuración, sin reescribir el modelo de datos.

6. **Extracción determinística primero; IA solo donde haga falta**
   - Priorizar extracción determinística (`pdftotext`, `pdfplumber`, parsers de tablas/Excel) para PDFs con texto nativo.
   - Reservar OCR o LLMs únicamente para PDFs escaneados, siempre validando la salida contra esquemas estrictos y cuadres aritméticos (suma de filas vs. totales del documento).

7. **Auditar también la calidad de publicación del portal**
   - Registrar explícitamente defectos del portal oficial: enlaces rotos, numerales vacíos, retrasos entre el período reportado y la fecha de publicación, y discrepancias entre el título en la web y el período real dentro del PDF.

---

## 3. Arquitectura de Datos y Pipeline

El sistema se divide en tres capas desacopladas:

1. **Capa 1 — Ingesta y Evidencia (`crawler` + `documents`)**
   - Descubre documentos por entidad, numeral y año.
   - Descarga de forma idempotente (no duplica si el `sha256` ya existe).
   - Calcula métricas automáticas de cumplimiento y puntualidad de publicación.

2. **Capa 2 — Extracción y Modelo Relacional (`parsers` + SQL)**
   - Base relacional (SQLite para prototipado local / PostgreSQL para producción). No introducir bases de datos de grafos dedicadas; los cruces entre personas, dependencias, períodos, salarios, presupuesto y proveedores se resuelven con tablas normalizadas e índices SQL.
   - Preservar siempre los campos crudos (`raw_name`, `raw_role`, `raw_amount`) junto a los normalizados (`normalized_name`, `amount_gtq`) para auditar errores de parsing.

3. **Capa 3 — Cruces y Portal Ciudadano**
   - Vistas y consultas orientadas a responder preguntas concretas del ciudadano:
     - ¿Qué tan transparente y puntual es la municipalidad publicando su información?
     - ¿Cómo cambia la planilla y el gasto en salarios entre administraciones y años?
     - ¿Quién entra, quién sale, en qué renglón y en qué dependencia?
     - ¿Cuánto presupuesto se asigna vs. cuánto se ejecuta realmente y en qué rubros?

---

## 4. Convenciones de Ingeniería

- **Idempotencia:** Cualquier script de ingesta o parsing debe poder ejecutarse múltiples veces sin duplicar registros ni corromper datos previos.
- **Separación de datos y código:** Los PDFs descargados y bases de datos locales no se versionan en Git (mantener en directorios ignorados como `data/`).
- **Normalización consistente:** Para cruces de personas y entidades, normalizar nombres (mayúsculas, sin tildes, espacios colapsados) en columnas dedicadas sin sobrescribir el texto original del PDF.
- **Verificación con muestras reales:** Todo parser nuevo debe validarse contra documentos reales descargados del portal, verificando conteo de filas y cuadre de montos antes de correrlo en lote.
- **Gestor de dependencias (`uv`):** Usar siempre `uv` para gestionar entornos virtuales, dependencias (`pyproject.toml`, `uv.lock`) y ejecución (`uv run ...`). No usar `pip` directo ni instalar paquetes globalmente.
- **Reglas estrictas de Python 3:**
  - Versión mínima: Python 3.12+ con `from __future__ import annotations`.
  - Tipado estricto en todo el código (`mypy --strict`, `warn_unreachable = true`, cero `Any` innecesarios; todas las funciones, métodos y estructuras tipadas explícitamente).
  - Linting y formato estricto con `ruff` (reglas `E`, `F`, `W`, `I`, `N`, `UP`, `B`, `A`, `C4`, `DTZ`, `PTH`, `SIM`, `ARG`, `ERA`, `RUF`, `ANN`).
  - Usar `pathlib.Path` en lugar de `os.path`, `datetime.now(UTC)` (siempre timezone-aware) y `dataclass(frozen=True)` o modelos tipados para estructuras de configuración y dominio.
  - **Límite de tamaño de archivo:** Ningún archivo fuente (`.py`, `.html`, `.css`, `.js`) debe superar las **500 líneas**. Verificado automáticamente con `scripts/check_line_limits.py` y `make check`.

