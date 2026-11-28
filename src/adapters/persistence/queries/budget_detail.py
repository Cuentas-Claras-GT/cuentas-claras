"""Consultas de detalle por Programa para el acordeón de Presupuesto."""

from __future__ import annotations

import sqlite3

EXPENSE_GROUP_LABELS: dict[str, str] = {
    "0": "Servicios Personales (Planilla y Dietas)",
    "1": "Servicios No Personales",
    "2": "Materiales y Suministros",
    "3": "Propiedad, Planta, Equipo e Intangibles (Inversión)",
    "4": "Transferencias",
    "5": "Activos Financieros",
    "6": "Otros Gastos",
    "7": "Deuda Pública",
    "9": "Asignaciones Globales",
}

INCOME_GROUP_LABELS: dict[str, str] = {
    "10": "Ingresos Tributarios",
    "11": "Ingresos No Tributarios",
    "13": "Venta de Bienes y Servicios",
    "14": "Ingresos de Operación (Servicios y EEMQ)",
    "15": "Rentas de la Propiedad",
    "16": "Transferencias Corrientes",
    "17": "Transferencias de Capital",
    "24": "Endeudamiento Público",
}


def eemq_filter_sql(flow_type: str, exclude_eemq: bool, alias: str = "") -> str:
    """Devuelve cláusula SQL para excluir la EEMQ cuando `exclude_eemq=True`."""
    if not exclude_eemq:
        return ""
    p = f"{alias}." if alias else ""
    if flow_type == "ingresos":
        return f" AND NOT ({p}funding_source LIKE '%-0003' OR {p}account_code LIKE '14.02.20.%')"
    return f" AND NOT ({p}program_code = '45' OR {p}funding_source LIKE '%-0003')"


def _pct(num: float, den: float) -> float:
    return round((num / den) * 100.0, 2) if den > 0 else 0.0


def query_income_groups(
    conn: sqlite3.Connection,
    entity_id: str,
    year: int,
    latest_ing_period: str | None,
    total_ing_vigente: float,
    exclude_eemq: bool = False,
) -> list[dict[str, object]]:
    """Agrupa ingresos por prefijo contable de 2 dígitos (10, 11, 13, 14, 15, 16, 17...)."""
    ex_sql = eemq_filter_sql("ingresos", exclude_eemq)
    if latest_ing_period is None:
        rows = conn.execute(
            f"""
            SELECT
                substr(account_code, 1, 2) AS grp,
                ROUND(SUM(asignado_gtq), 2) AS vigente,
                0.0 AS percibido_ytd
            FROM budget_entries
            WHERE entity_id = ? AND year = ? AND flow_type = 'ingresos'{ex_sql}
            GROUP BY grp
            HAVING vigente > 0
            ORDER BY vigente DESC
            """,
            (entity_id, year),
        ).fetchall()
    else:
        rows = conn.execute(
            f"""
            SELECT
                substr(account_code, 1, 2) AS grp,
                ROUND(SUM(CASE WHEN period = ? THEN vigente_gtq ELSE 0.0 END), 2) AS vigente,
                ROUND(SUM(devengado_gtq), 2) AS percibido_ytd
            FROM budget_execution_entries
            WHERE entity_id = ? AND year = ? AND flow_type = 'ingresos'{ex_sql}
            GROUP BY grp
            HAVING vigente > 0 OR percibido_ytd > 0
            ORDER BY vigente DESC
            """,
            (latest_ing_period, entity_id, year),
        ).fetchall()

    return [
        {
            "income_group": str(r["grp"]),
            "label": INCOME_GROUP_LABELS.get(str(r["grp"]), f"Grupo {r['grp']}"),
            "vigente_gtq": float(r["vigente"]),
            "percibido_ytd_gtq": float(r["percibido_ytd"]),
            "pct_of_vigente": _pct(float(r["vigente"]), total_ing_vigente),
            "execution_pct": _pct(float(r["percibido_ytd"]), float(r["vigente"])),
        }
        for r in rows
    ]


def query_budget_program_detail(
    conn: sqlite3.Connection,
    entity_id: str,
    year: int,
    program_code: str,
    exclude_eemq: bool = False,
) -> dict[str, object]:
    """Desglosa un programa en Inversión vs. Funcionamiento, grupos, obras y renglones."""
    period_row = conn.execute(
        """
        SELECT MAX(period) AS latest_period
        FROM budget_execution_entries
        WHERE entity_id = ? AND year = ? AND flow_type = 'egresos' AND period IS NOT NULL
        """,
        (entity_id, year),
    ).fetchone()
    latest_period = (
        str(period_row["latest_period"]) if period_row and period_row["latest_period"] else None
    )

    if latest_period is not None:
        table = "budget_execution_entries"
        vig_expr = "COALESCE(SUM(CASE WHEN be.period = ? THEN be.vigente_gtq ELSE 0.0 END), 0.0)"
        dev_expr = "COALESCE(SUM(be.devengado_gtq), 0.0)"
        url_expr = "MAX(CASE WHEN be.period = ? THEN d.source_url ELSE '' END)"
        page_expr = "MIN(CASE WHEN be.period = ? THEN be.page_number ELSE NULL END)"
        lead_params: tuple[object, ...] = (latest_period,)
        link_params: tuple[object, ...] = (latest_period, latest_period, latest_period)
    else:
        table = "budget_entries"
        vig_expr = "COALESCE(SUM(be.asignado_gtq), 0.0)"
        dev_expr = "0.0"
        url_expr = "MAX(d.source_url)"
        page_expr = "MIN(be.page_number)"
        lead_params = ()
        link_params = ()

    where_sql = (
        "be.entity_id = ? AND be.year = ? AND be.flow_type = 'egresos' AND be.program_code = ?"
        + eemq_filter_sql("egresos", exclude_eemq, "be")
    )
    filter_params: tuple[object, ...] = (entity_id, year, program_code)

    cls_rows = conn.execute(
        f"""
        SELECT
            be.spending_class,
            ROUND({vig_expr}, 2) AS vigente,
            ROUND({dev_expr}, 2) AS dev_ytd
        FROM {table} be
        WHERE {where_sql}
        GROUP BY be.spending_class
        ORDER BY vigente DESC
        """,
        (*lead_params, *filter_params),
    ).fetchall()

    grp_rows = conn.execute(
        f"""
        SELECT
            be.expense_group,
            ROUND({vig_expr}, 2) AS vigente,
            ROUND({dev_expr}, 2) AS dev_ytd
        FROM {table} be
        WHERE {where_sql}
        GROUP BY be.expense_group
        ORDER BY vigente DESC, be.expense_group ASC
        """,
        (*lead_params, *filter_params),
    ).fetchall()

    total_vig = round(sum(float(r["vigente"]) for r in grp_rows), 2)
    total_dev = round(sum(float(r["dev_ytd"]) for r in grp_rows), 2)
    sal_vig = round(sum(float(r["vigente"]) for r in grp_rows if str(r["expense_group"]) == "0"), 2)
    sal_dev = round(sum(float(r["dev_ytd"]) for r in grp_rows if str(r["expense_group"]) == "0"), 2)
    inv_vig = round(sum(float(r["vigente"]) for r in grp_rows if str(r["expense_group"]) == "3"), 2)
    inv_dev = round(sum(float(r["dev_ytd"]) for r in grp_rows if str(r["expense_group"]) == "3"), 2)
    other_vig = round(max(0.0, total_vig - sal_vig - inv_vig), 2)
    other_dev = round(max(0.0, total_dev - sal_dev - inv_dev), 2)

    by_spending_class: list[dict[str, object]] = [
        {
            "spending_class": str(r["spending_class"]),
            "label": (
                "Inversión y Proyectos" if r["spending_class"] == "inversion" else "Funcionamiento"
            ),
            "vigente_gtq": float(r["vigente"]),
            "pct_of_program": _pct(float(r["vigente"]), total_vig),
            "devengado_ytd_gtq": float(r["dev_ytd"]),
            "execution_pct": _pct(float(r["dev_ytd"]), float(r["vigente"])),
        }
        for r in cls_rows
    ]

    by_group: list[dict[str, object]] = [
        {
            "expense_group": str(r["expense_group"]),
            "label": EXPENSE_GROUP_LABELS.get(
                str(r["expense_group"]), f"Grupo {r['expense_group']}"
            ),
            "vigente_gtq": float(r["vigente"]),
            "pct_of_program": _pct(float(r["vigente"]), total_vig),
            "devengado_ytd_gtq": float(r["dev_ytd"]),
            "execution_pct": _pct(float(r["dev_ytd"]), float(r["vigente"])),
        }
        for r in grp_rows
    ]

    work_rows = conn.execute(
        f"""
        SELECT
            be.project_code,
            MAX(be.project_name) AS project_name,
            be.activity_code,
            MAX(be.activity_name) AS activity_name,
            be.work_code,
            MAX(be.work_name) AS work_name,
            be.spending_class,
            ROUND({vig_expr}, 2) AS vigente,
            ROUND({dev_expr}, 2) AS dev_ytd,
            {url_expr} AS source_url,
            {page_expr} AS page_number
        FROM {table} be
        JOIN documents d ON d.id = be.document_id
        WHERE {where_sql}
        GROUP BY be.project_code, be.activity_code, be.work_code, be.spending_class
        ORDER BY vigente DESC
        LIMIT 18
        """,
        (*link_params, *filter_params),
    ).fetchall()

    by_work: list[dict[str, object]] = [
        {
            "project_code": str(r["project_code"]),
            "project_name": str(r["project_name"]),
            "activity_code": str(r["activity_code"]),
            "activity_name": str(r["activity_name"]),
            "work_code": str(r["work_code"]),
            "work_name": str(r["work_name"]),
            "spending_class": str(r["spending_class"]),
            "vigente_gtq": float(r["vigente"]),
            "pct_of_program": _pct(float(r["vigente"]), total_vig),
            "devengado_ytd_gtq": float(r["dev_ytd"]),
            "execution_pct": _pct(float(r["dev_ytd"]), float(r["vigente"])),
            "source_url": str(r["source_url"] or ""),
            "page_number": int(r["page_number"]) if r["page_number"] is not None else 1,
        }
        for r in work_rows
    ]

    item_rows = conn.execute(
        f"""
        SELECT
            be.renglon,
            MAX(be.description) AS description,
            be.spending_class,
            ROUND({vig_expr}, 2) AS vigente,
            ROUND({dev_expr}, 2) AS dev_ytd,
            {url_expr} AS source_url,
            {page_expr} AS page_number
        FROM {table} be
        JOIN documents d ON d.id = be.document_id
        WHERE {where_sql}
        GROUP BY be.renglon, be.spending_class
        ORDER BY vigente DESC
        LIMIT 15
        """,
        (*link_params, *filter_params),
    ).fetchall()

    top_items: list[dict[str, object]] = [
        {
            "renglon": str(r["renglon"]),
            "description": str(r["description"]),
            "spending_class": str(r["spending_class"]),
            "vigente_gtq": float(r["vigente"]),
            "pct_of_program": _pct(float(r["vigente"]), total_vig),
            "devengado_ytd_gtq": float(r["dev_ytd"]),
            "execution_pct": _pct(float(r["dev_ytd"]), float(r["vigente"])),
            "source_url": str(r["source_url"] or ""),
            "page_number": int(r["page_number"]) if r["page_number"] is not None else 1,
        }
        for r in item_rows
    ]

    return {
        "entity_id": entity_id,
        "year": year,
        "period": latest_period or str(year),
        "program_code": program_code,
        "summary": {
            "vigente_gtq": total_vig,
            "devengado_ytd_gtq": total_dev,
            "execution_pct": _pct(total_dev, total_vig),
            "salaries_vigente_gtq": sal_vig,
            "salaries_devengado_gtq": sal_dev,
            "salaries_pct": _pct(sal_vig, total_vig),
            "investment_phys_vigente_gtq": inv_vig,
            "investment_phys_devengado_gtq": inv_dev,
            "investment_phys_pct": _pct(inv_vig, total_vig),
            "other_vigente_gtq": other_vig,
            "other_devengado_gtq": other_dev,
            "other_pct": _pct(other_vig, total_vig),
        },
        "by_spending_class": by_spending_class,
        "by_group": by_group,
        "by_work": by_work,
        "top_items": top_items,
    }


def query_budget_entries(
    conn: sqlite3.Connection,
    entity_id: str,
    year: int,
    flow_type: str = "egresos",
    spending_class: str = "",
    expense_group: str = "",
    search: str = "",
    limit: int = 50,
    offset: int = 0,
    exclude_eemq: bool = False,
) -> dict[str, object]:
    """Lista partidas presupuestarias paginadas (del último mes ejecutado o presupuesto inicial)."""
    flow = flow_type if flow_type in {"egresos", "ingresos"} else "egresos"
    p_row = conn.execute(
        """
        SELECT MAX(period) AS latest_period
        FROM budget_execution_entries
        WHERE entity_id = ? AND year = ? AND flow_type = ? AND period IS NOT NULL
        """,
        (entity_id, year, flow),
    ).fetchone()
    latest_period = str(p_row["latest_period"]) if p_row and p_row["latest_period"] else None

    if latest_period is not None:
        where = ["be.entity_id = ?", "be.period = ?", "be.flow_type = ?"]
        params: list[object] = [entity_id, latest_period, flow]
        table = "budget_execution_entries"
        amount_cols = (
            "be.asignado_gtq, be.modificado_gtq, be.vigente_gtq, "
            "be.devengado_gtq, be.pagado_gtq, be.saldo_disponible_gtq"
        )
    else:
        where = ["be.entity_id = ?", "be.year = ?", "be.flow_type = ?"]
        params = [entity_id, year, flow]
        table = "budget_entries"
        amount_cols = (
            "be.asignado_gtq, 0.0 AS modificado_gtq, be.asignado_gtq AS vigente_gtq, "
            "0.0 AS devengado_gtq, 0.0 AS pagado_gtq, be.asignado_gtq AS saldo_disponible_gtq"
        )

    if spending_class.strip() and flow == "egresos":
        where.append("be.spending_class = ?")
        params.append(spending_class.strip())
    if expense_group.strip() and flow == "egresos":
        where.append("be.expense_group = ?")
        params.append(expense_group.strip())
    if search.strip():
        like = f"%{search.strip()}%"
        where.append(
            "(be.description LIKE ? OR be.program_name LIKE ? OR be.project_name LIKE ? "
            "OR be.work_name LIKE ? OR be.renglon LIKE ? OR be.account_code LIKE ?)"
        )
        params.extend([like, like, like, like, like, like])

    where_sql = " AND ".join(where) + eemq_filter_sql(flow, exclude_eemq, "be")
    total_row = conn.execute(
        f"SELECT COUNT(*) AS cnt FROM {table} be WHERE {where_sql}",
        params,
    ).fetchone()
    total = int(total_row["cnt"]) if total_row else 0

    rows = conn.execute(
        f"""
        SELECT
            be.page_number, be.account_code, be.program_code, be.program_name,
            be.project_code, be.project_name, be.work_code, be.work_name,
            be.renglon, be.expense_group, be.spending_class, be.funding_source,
            be.description, {amount_cols}, d.source_url
        FROM {table} be
        JOIN documents d ON d.id = be.document_id
        WHERE {where_sql}
        ORDER BY vigente_gtq DESC, be.id ASC
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    return {
        "entity_id": entity_id,
        "year": year,
        "period": latest_period or str(year),
        "flow_type": flow,
        "total": total,
        "items": [dict(r) for r in rows],
    }
