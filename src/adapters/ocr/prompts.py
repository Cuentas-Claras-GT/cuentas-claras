"""Prompts estructurados para extracción OCR página por página con Gemini u Ollama."""

from __future__ import annotations

PROMPT_03_PAGE = """Analiza esta IMAGEN (página {page_number}) de un PDF oficial municipal
de Guatemala (Decreto 57-2008 LAIP). Se espera que sea del Numeral 03: Directorio de empleados.
Si esta página NO pertenece a un directorio de empleados (por ejemplo, es un contrato de
arrendamiento, presupuesto u otro documento), pon "is_expected_numeral": false y "rows": [].
Si SÍ corresponde, extrae TODAS las filas visibles en esta página con exactitud literal:
- Transcribe "raw_name", "raw_role" y "raw_org_unit" EXACTAMENTE como aparecen en cada celda,
  sin abreviar, sin expandir abreviaturas, sin cambiar orden de apellidos ni corregir ortografía.
- Si el texto de una celda ocupa 2 o más líneas (ej. un cargo largo), únelo con un espacio.
- No mezcles la columna Cargo ("raw_role") con Dependencia ("raw_org_unit"), ni omitas
  números romanos o grados (ej. "I", "II", "III", "OFICIAL I").
- Para reducir tokens, omite en cada fila las claves vacías (solo incluye campos con valor).
Responde únicamente con JSON válido usando exactamente esta estructura:
{{
  "is_expected_numeral": true,
  "detected_document_type": "Directorio de empleados",
  "period_inside_pdf": "YYYY-MM o null",
  "updated_inside_pdf": "fecha actualización o null",
  "rows": [
    {{
      "row_number": 1,
      "raw_name": "Nombre completo exacto",
      "raw_role": "Cargo exacto",
      "raw_org_unit": "Dependencia exacta",
      "office_address": "",
      "phone": "",
      "extension": "",
      "mobile": "",
      "email": ""
    }}
  ]
}}"""

PROMPT_04_PAGE = """Analiza esta IMAGEN (página {page_number}) de un PDF oficial municipal
de Guatemala (Decreto 57-2008 LAIP). Se espera que sea del Numeral 04: Remuneraciones o Dietas.
Si esta página NO corresponde a remuneraciones/planilla/dietas, pon "is_expected_numeral": false
y "rows": [].
Si SÍ corresponde, lee TODAS las columnas de izquierda a derecha con máxima precisión:
- Transcribe "raw_name", "raw_role" y "raw_org_unit" EXACTAMENTE como aparecen en cada celda,
  sin abreviar ni expandir abreviaturas y uniendo celdas multilínea con un espacio.
- Renglón exacto (ej. "011", "022", "029", "062", quitando comillas).
- Dietas (columna Dietas) y Sueldo Base (columna Sueldo Base) son montos distintos; léelos ambos.
- Suma en "bonuses_gtq" todas las bonificaciones de la fila (Bono Incentivo, Bonificación
  Profesional, Bono Antigüedad, Bonificación Día de Feria, Bono 14, Aguinaldo, Bono Específico).
- Los montos deben ser float exactos sin redondear centavos
  (ej. Q 14,000.00 -> 14000.0; Q 8.767,00 -> 8767.0; "Q. -" -> 0.0).
- Para reducir tokens, omite en cada fila las claves vacías o 0.0 (solo incluye campos con valor).
Responde únicamente con JSON válido usando exactamente esta estructura:
{{
  "is_expected_numeral": true,
  "detected_document_type": "Remuneraciones o Dietas",
  "record_type": "planilla o dietas",
  "period_inside_pdf": "YYYY-MM o null",
  "updated_inside_pdf": "fecha actualización o null",
  "rows": [
    {{
      "row_number": 1,
      "renglon": "011",
      "raw_name": "Nombre completo exacto",
      "raw_role": "Cargo exacto",
      "raw_org_unit": "Dependencia exacta",
      "sessions_count": 0,
      "dietas_gtq": 0.0,
      "base_salary_gtq": 0.0,
      "bonuses_gtq": 0.0,
      "representation_gtq": 0.0,
      "total_income_gtq": 0.0,
      "total_deductions_gtq": 0.0,
      "net_pay_gtq": 0.0,
      "viaticos_gtq": 0.0
    }}
  ]
}}"""
