# ADR-0002: Verificación Eficiente de OCR y Gatekeeping con `gemini-decision-1`

- **Estado:** Aceptado
- **Fecha:** 2026-11-27
- **Contexto:** Extracción multimodal de documentos municipales escaneados (LAIP Decreto 57-2008) y validación objetiva de hallazgos en `audit_findings`.

---

## 1. Problema

Cuando un documento oficial viene escaneado (`needs_ocr`) y se extrae con un LLM multimodal (`gemini-2.5-flash` página por página), cualquier diferencia aritmética detectada por [audit.py](file:///Users/csimon/code/lainformacion-publica/src/audit.py) puede tener dos orígenes distintos:

1. **Error real publicado por la entidad** (ej. Cajolá `2026-04`, donde la municipalidad imprimió `Dietas Q 14,000 + Base Q 13,000 + Bono Q 250 = Total Ingreso Q 25,250`).
2. **Error de lectura OCR** (ej. omitir una columna estrecha o confundir un `1` con un `0`).

Re-extraer cada fila con un modelo generativo para verificar es lento, redundante en las filas que ya cuadran y genera tokens de salida innecesarios. Además, algunas entidades suben documentos ajenos dentro de un numeral (ej. contratos de arrendamiento dentro del Numeral `03`), desperdiciando cómputo OCR si se procesan completos antes de clasificarlos.

---

## 2. Decisión: Cascada en 3 Capas con `gemini-decision-1`

Se adopta la **Decisions API** (`POST https://generativelanguage.googleapis.com/v1beta/decisions`, modelo `gemini-decision-1`), que evalúa lotes de preguntas tipadas (`noul` Sí/No, `choice`, `score`) sobre una imagen compartida en un único forward pass con **0 tokens de salida** (~$\$0.10$ / 1M tokens de entrada).

### Capa 0 — Gatekeeper previo al OCR (Página 1)
- Antes de ejecutar extracción página por página sobre un PDF `needs_ocr`, se evalúa únicamente la página 1 con `gatekeep_page_image`:
  - Pregunta `noul`: *¿Corresponde al numeral esperado (`03` o `04`)?*
  - Pregunta `choice`: clasificación del documento (`directorio`, `planilla`, `dietas`, `contrato_o_licitacion`, `otro`).
- Si el documento está fuera de numeral, se marca `wrong_document` sin gastar extracción OCR en el resto de páginas.

### Capa 1 — Filtro aritmético determinístico (Costo \$0)
- `audit.py` ejecuta las reglas de cuadre aritmético (`Base + Dietas + Bonos + Repr == Total Ingreso` y `Total Ingreso - Descuentos == Líquido`) sobre todas las filas.
- Toda fila que cuadra exactamente **no consume ninguna llamada de verificación**.

### Capa 2 — Verificación por lotes solo sobre páginas con incoherencias (`src/verify_ocr.py`)
- Se agrupan los hallazgos `unverified` de `audit_findings` por `(document_id, page_number)`.
- Cada página afectada se renderiza a PNG (200 DPI) **una sola vez** y se envía junto con preguntas `noul` **atómicas por campo** para cada fila con hallazgo (ej. preguntar por separado por `Dietas`, `Sueldo Base`, `Total Ingreso` y `Líquido` de esa fila).
- El score final de verificación del hallazgo es `min(probabilidad_atomica)` entre los campos consultados:
  - **`score >= 0.70` -> `verified_official_error`**: el OCR leyó correctamente; la incoherencia está impresa en el PDF oficial.
  - **`score <= 0.35` -> `suspected_ocr_error`**: alta probabilidad de error de lectura OCR; candidato a re-extracción puntual de esa página.
  - **`0.35 < score < 0.70` -> `needs_human_review`**: zona ambigua que requiere inspección visual directa mediante el enlace `PDF p.N`.

---

## 3. Extensión futura a Tier 2 (ADR-0001)

En contratos y licitaciones (`11`, `14`, `19`, `20`, `22`), `gemini-decision-1` actuará como filtro previo de bajo costo evaluando preguntas `noul` de riesgo contractual antes de enviar el documento completo al LLM generativo que extrae citas literales.
