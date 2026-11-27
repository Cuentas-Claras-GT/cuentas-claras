# ADR-0001: Detección de Cláusulas Atípicas y Abusivas en Contratos Públicos ("Regla de los M&M Marrones")

- **Estado:** Propuesto (para Tier 2: numerales `11`, `14`, `19`, `20`, `22`)
- **Fecha:** 2026-11-27
- **Contexto:** Ley de Acceso a la Información Pública (Decreto 57-2008) — Auditoría ciudadana de contratos, bases de licitación, arrendamientos y compras municipales.

---

## 1. Contexto y Motivación

En tablas numéricas (directorio, remuneraciones, presupuesto), la extracción determinística (`pdfplumber`, CSV, Excel) resuelve prácticamente el 100% del problema. Sin embargo, en **documentos legales y contractuales** (contratos administrativos, arrendamientos, mantenimiento, fianzas, términos de referencia y actas), la información crítica para el ciudadano no está solo en los montos, sino en **el texto de las cláusulas**:

- Condiciones desventajosas o abusivas contra la municipalidad (renuncia a penalizaciones, mora unilateral, indemnizaciones asimétricas).
- Cláusulas escondidas o fuera de lugar ("cláusula tipo *Van Halen / Brown M&Ms*"): estipulaciones anómalas, absurdas, copiadas de otro contrato, o insertadas para ver si nadie leyó el documento, o para colar obligaciones ocultas.
- Indicios técnicos objetivos de direccionamiento o cierre de competencia (marcas específicas sin "o equivalente", plazos de entrega imposibles salvo para quien ya tiene el bien, requisitos arbitrarios).

Las expresiones regulares no bastan para detectar semánticamente este tipo de cláusulas, por lo que aquí sí se justifica el uso acotado de un **LLM económico** bajo reglas estrictas de costo, reproducibilidad y rigor factual.

---

## 2. Decisión de Arquitectura

### 2.1 Pipeline híbrido en 2 fases

1. **Fase determinística previa (obligatoria):**
   - Extraer texto nativo por página (`pdfplumber` / `pdftotext`); usar OCR únicamente si no hay texto nativo.
   - Extraer metadatos estructurados cuando existan (NOG, NPG, NIT, proveedor, monto total, plazo, fecha de suscripción).
   - Comparar longitud y estructura contra documentos del mismo numeral/tipo para identificar anexos o cláusulas atípicas sin gastar tokens innecesarios.
2. **Fase de auditoría semántica con LLM económico (solo prosa contractual):**
   - Ejecutar una única pasada estructurada por documento (o por bloque de cláusulas), **cacheada por `sha256` + `prompt_version`**, para no re-procesar archivos inmutables.
   - Usar modelos de bajo costo y salida **JSON estricta** validada con esquema tipado.

### 2.2 Taxonomía de hallazgos ("Brown M&Ms" y asimetrías)

Cada hallazgo emitido por el analizador debe clasificarse en una categoría objetiva:

| Categoría | Qué busca detectar |
| :--- | :--- |
| `atypical_or_alien_clause` | Cláusulas extrañas, incoherentes con el objeto del contrato, referencias a otra entidad/año/municipio ("copy-paste"), o estipulaciones insólitas tipo *Brown M&Ms*. |
| `asymmetric_liability` | Desequilibrio contractual contra la entidad pública: exención de multas por atraso del proveedor, pago anticipado sin fianza de cumplimiento, renuncia de la entidad a reclamos o prórrogas automáticas sin revisión. |
| `restrictive_specification` | Requisitos en bases/contratos que restringen competencia de forma verificable (marca/modelo único sin equivalencia, plazo de entrega irreal tras adjudicación, experiencia hiperespecífica). |
| `internal_inconsistency` | Contradicciones dentro del mismo documento: montos en letras vs. números, fechas imposibles (contrato firmado después de la fecha de entrega), o anexos faltantes citados en el texto. |

### 2.3 Contrato de salida y trazabilidad obligatoria

Ningún hallazgo puede mostrarse en el portal sin cita verificable. Esquema mínimo por hallazgo:

- `document_id` y `sha256`
- `page_number`: página exacta del PDF donde aparece la cláusula
- `clause_ref`: número o título de la cláusula (ej. `"CLÁUSULA DÉCIMA SEGUNDA"`)
- `category`: una de las categorías de la taxonomía anterior
- `severity_signal`: `info` | `review` | `high_anomaly` (indicador técnico de revisión, no veredicto legal)
- `exact_quote`: **cita textual literal** extraída del documento (verificada contra el texto crudo del PDF para descartar alucinaciones del modelo)
- `factual_explanation`: explicación neutra de qué establece la cláusula y por qué se desvía de la práctica contractual estándar o del propio documento.

### 2.4 Guardrail anti-alucinación y rigor factual

- **Verificación de cita:** antes de persistir un hallazgo en SQLite/PostgreSQL, el código debe comprobar determinísticamente que `exact_quote` (normalizado) aparece en el texto extraído de `page_number`. Si el modelo inventa o parafrasea la cita, el hallazgo se descarta o se marca inválido.
- **Cero acusaciones:** el portal nunca etiqueta un contrato como "corrupto" o "ilegal"; expone *"Cláusula atípica / asimetría detectada para revisión ciudadana"* junto al texto exacto y el enlace al PDF oficial.

---

## 3. Consecuencias

- **Positivas:**
  - Costo marginal mínimo gracias al cacheo por `sha256` y al uso de modelos económicos únicamente sobre contratos reales.
  - Diferenciación real frente a otros portales: no solo lista compras, sino que resalta qué hay escondido dentro de la letra pequeña de cada contrato.
  - Cero riesgo de alucinaciones visibles en el portal gracias a la validación literal de `exact_quote` contra el texto del PDF.
- **Compromisos:**
  - Requiere versionar `prompt_version` para poder re-evaluar contratos antiguos cuando mejore la taxonomía.
  - En Tier 1 (`03`, `04`, `07`, `08`) este módulo **no** se ejecuta; entra en funcionamiento al activar **Tier 2** (`11`, `14`, `19`, `20`, `22`).
