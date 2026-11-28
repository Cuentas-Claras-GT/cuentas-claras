"""Consultas SQL para Presupuesto (Numeral 07) y Ejecución Presupuestaria (Numeral 08)."""

from __future__ import annotations

import sqlite3

from src.adapters.persistence.queries.budget_detail import (
    EXPENSE_GROUP_LABELS,
    eemq_filter_sql,
    query_income_groups,
)


def _pct(num: float, den: float) -> float:
    return round((num / den) * 100.0, 2) if den > 0 else 0.0


def _available_years(conn: sqlite3.Connection, entity_id: str) -> list[int]:
    rows = conn.execute(
        """
        SELECT DISTINCT year FROM budget_entries WHERE entity_id = ?
        UNION
        SELECT DISTINCT year FROM budget_execution_entries WHERE entity_id = ?
        ORDER BY year DESC
        """,
        (entity_id, entity_id),
    ).fetchall()
    return [int(r["year"]) for r in rows]


def _latest_exec_period(
    conn: sqlite3.Connection,
    entity_id: str,
    year: int,
    flow_type: str,
) -> tuple[str | None, int]:
    row = conn.execute(
        """
        SELECT MAX(period) AS latest_period, COUNT(DISTINCT period) AS months_count
        FROM budget_execution_entries
        WHERE entity_id = ? AND year = ? AND flow_type = ? AND period IS NOT NULL
        """,
        (entity_id, year, flow_type),
    ).fetchone()
    if row is None or row["latest_period"] is None:
        return (None, 0)
    return (str(row["latest_period"]), int(row["months_count"]))


def _query_flow_totals(
    conn: sqlite3.Connection,
    entity_id: str,
    year: int,
    flow_type: str,
    latest_period: str | None,
    months_count: int,
    exclude_eemq: bool = False,
) -> dict[str, object]:
    ex_sql = eemq_filter_sql(flow_type, exclude_eemq)
    initial_row = conn.execute(
        f"""
        SELECT COALESCE(SUM(asignado_gtq), 0.0) AS asignado
        FROM budget_entries
        WHERE entity_id = ? AND year = ? AND flow_type = ?{ex_sql}
        """,
        (entity_id, year, flow_type),
    ).fetchone()
    initial_asignado = round(float(initial_row["asignado"]) if initial_row else 0.0, 2)

    if latest_period is None:
        return {
            "asignado_gtq": initial_asignado,
            "modificado_gtq": 0.0,
            "vigente_gtq": initial_asignado,
            "compromiso_ytd_gtq": 0.0,
            "devengado_ytd_gtq": 0.0,
            "pagado_ytd_gtq": 0.0,
            "saldo_disponible_gtq": initial_asignado,
            "execution_pct": 0.0,
            "months_covered": 0,
            "latest_period": None,
        }

    latest_row = conn.execute(
        f"""
        SELECT
            COALESCE(SUM(asignado_gtq), 0.0) AS asignado,
            COALESCE(SUM(modificado_gtq), 0.0) AS modificado,
            COALESCE(SUM(vigente_gtq), 0.0) AS vigente,
            COALESCE(SUM(saldo_disponible_gtq), 0.0) AS saldo_disp
        FROM budget_execution_entries
        WHERE entity_id = ? AND period = ? AND flow_type = ?{ex_sql}
        """,
        (entity_id, latest_period, flow_type),
    ).fetchone()

    ytd_row = conn.execute(
        f"""
        SELECT
            COALESCE(SUM(compromiso_gtq), 0.0) AS comp_ytd,
            COALESCE(SUM(devengado_gtq), 0.0) AS dev_ytd,
            COALESCE(SUM(pagado_gtq), 0.0) AS pag_ytd
        FROM budget_execution_entries
        WHERE entity_id = ? AND year = ? AND flow_type = ?{ex_sql}
        """,
        (entity_id, year, flow_type),
    ).fetchone()

    asignado = round(float(latest_row["asignado"]) if latest_row else initial_asignado, 2)
    modificado = round(float(latest_row["modificado"]) if latest_row else 0.0, 2)
    vigente = round(float(latest_row["vigente"]) if latest_row else initial_asignado, 2)
    saldo_disp = round(float(latest_row["saldo_disp"]) if latest_row else 0.0, 2)
    comp_ytd = round(float(ytd_row["comp_ytd"]) if ytd_row else 0.0, 2)
    dev_ytd = round(float(ytd_row["dev_ytd"]) if ytd_row else 0.0, 2)
    pag_ytd = round(float(ytd_row["pag_ytd"]) if ytd_row else 0.0, 2)

    return {
        "asignado_gtq": asignado or initial_asignado,
        "modificado_gtq": modificado,
        "vigente_gtq": vigente,
        "compromiso_ytd_gtq": comp_ytd,
        "devengado_ytd_gtq": dev_ytd,
        "pagado_ytd_gtq": pag_ytd,
        "saldo_disponible_gtq": saldo_disp,
        "execution_pct": _pct(dev_ytd, vigente),
        "months_covered": months_count,
        "latest_period": latest_period,
    }


def _query_spending_breakdown(
    conn: sqlite3.Connection,
    entity_id: str,
    year: int,
    latest_period: str | None,
    total_vigente: float,
    exclude_eemq: bool = False,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    ex_sql = eemq_filter_sql("egresos", exclude_eemq)
    if latest_period is None:
        table = "budget_entries"
        params: tuple[object, ...] = (entity_id, year)
        vig_expr, dev_expr, pag_expr = "COALESCE(SUM(asignado_gtq), 0.0)", "0.0", "0.0"
    else:
        table = "budget_execution_entries"
        params = (latest_period, entity_id, year)
        vig_expr = "COALESCE(SUM(CASE WHEN period = ? THEN vigente_gtq ELSE 0.0 END), 0.0)"
        dev_expr = "COALESCE(SUM(devengado_gtq), 0.0)"
        pag_expr = "COALESCE(SUM(pagado_gtq), 0.0)"

    class_rows = conn.execute(
        f"""
        SELECT spending_class, {vig_expr} AS vigente, {dev_expr} AS dev_ytd, {pag_expr} AS pag_ytd
        FROM {table}
        WHERE entity_id = ? AND year = ? AND flow_type = 'egresos'{ex_sql}
        GROUP BY spending_class
        ORDER BY vigente DESC
        """,
        params,
    ).fetchall()
    by_class: list[dict[str, object]] = [
        {
            "spending_class": str(r["spending_class"]),
            "label": (
                "Inversión y Proyectos" if r["spending_class"] == "inversion" else "Funcionamiento"
            ),
            "vigente_gtq": round(float(r["vigente"]), 2),
            "devengado_ytd_gtq": round(float(r["dev_ytd"]), 2),
            "pagado_ytd_gtq": round(float(r["pag_ytd"]), 2),
            "pct_of_vigente": _pct(float(r["vigente"]), total_vigente),
            "execution_pct": _pct(float(r["dev_ytd"]), float(r["vigente"])),
        }
        for r in class_rows
    ]

    grp_rows = conn.execute(
        f"""
        SELECT expense_group, {vig_expr} AS vigente, {dev_expr} AS dev_ytd, {pag_expr} AS pag_ytd
        FROM {table}
        WHERE entity_id = ? AND year = ? AND flow_type = 'egresos'{ex_sql}
        GROUP BY expense_group
        ORDER BY expense_group ASC
        """,
        params,
    ).fetchall()
    by_group: list[dict[str, object]] = [
        {
            "expense_group": str(r["expense_group"]),
            "label": EXPENSE_GROUP_LABELS.get(
                str(r["expense_group"]), f"Grupo {r['expense_group']}"
            ),
            "vigente_gtq": round(float(r["vigente"]), 2),
            "devengado_ytd_gtq": round(float(r["dev_ytd"]), 2),
            "pagado_ytd_gtq": round(float(r["pag_ytd"]), 2),
            "pct_of_vigente": _pct(float(r["vigente"]), total_vigente),
            "execution_pct": _pct(float(r["dev_ytd"]), float(r["vigente"])),
        }
        for r in grp_rows
    ]
    return (by_class, by_group)


def _query_monthly_series(
    conn: sqlite3.Connection,
    entity_id: str,
    year: int,
    exclude_eemq: bool = False,
) -> list[dict[str, object]]:
    ex_both = ""
    if exclude_eemq:
        ex_both = (
            " AND NOT (be.flow_type = 'egresos' AND (be.program_code = '45' "
            "OR be.funding_source LIKE '%-0003'))"
            " AND NOT (be.flow_type = 'ingresos' AND (be.funding_source LIKE '%-0003' "
            "OR be.account_code LIKE '14.02.20.%'))"
        )
    rows = conn.execute(
        f"""
        SELECT
            be.period,
            be.flow_type,
            ROUND(SUM(be.vigente_gtq), 2) AS vigente,
            ROUND(SUM(be.devengado_gtq), 2) AS devengado,
            ROUND(SUM(be.pagado_gtq), 2) AS pagado,
            MAX(d.source_url) AS source_url
        FROM budget_execution_entries be
        JOIN documents d ON d.id = be.document_id
        WHERE be.entity_id = ? AND be.year = ? AND be.period IS NOT NULL{ex_both}
        GROUP BY be.period, be.flow_type
        ORDER BY be.period ASC
        """,
        (entity_id, year),
    ).fetchall()

    by_period: dict[str, dict[str, object]] = {}
    for r in rows:
        period = str(r["period"])
        slot = by_period.setdefault(
            period,
            {
                "period": period,
                "egresos_vigente_gtq": 0.0,
                "egresos_devengado_gtq": 0.0,
                "egresos_pagado_gtq": 0.0,
                "ingresos_percibido_gtq": 0.0,
                "egresos_source_url": "",
                "ingresos_source_url": "",
            },
        )
        if r["flow_type"] == "egresos":
            slot["egresos_vigente_gtq"] = float(r["vigente"])
            slot["egresos_devengado_gtq"] = float(r["devengado"])
            slot["egresos_pagado_gtq"] = float(r["pagado"])
            slot["egresos_source_url"] = str(r["source_url"])
        else:
            slot["ingresos_percibido_gtq"] = float(r["devengado"])
            slot["ingresos_source_url"] = str(r["source_url"])

    return [by_period[p] for p in sorted(by_period)]


def _query_programs(
    conn: sqlite3.Connection,
    entity_id: str,
    year: int,
    latest_period: str | None,
    exclude_eemq: bool = False,
) -> list[dict[str, object]]:
    ex_sql = eemq_filter_sql("egresos", exclude_eemq, "be")
    if latest_period is None:
        rows = conn.execute(
            f"""
            SELECT
                be.program_code,
                MAX(be.program_name) AS program_name,
                ROUND(SUM(be.asignado_gtq), 2) AS vigente,
                ROUND(
                    SUM(
                        CASE
                            WHEN be.spending_class = 'inversion' THEN be.asignado_gtq
                            ELSE 0.0
                        END
                    ),
                    2
                ) AS inv_vigente,
                ROUND(
                    SUM(
                        CASE
                            WHEN be.spending_class = 'funcionamiento' THEN be.asignado_gtq
                            ELSE 0.0
                        END
                    ),
                    2
                ) AS fun_vigente,
                0.0 AS dev_ytd,
                0.0 AS pag_ytd,
                MAX(d.source_url) AS source_url,
                MIN(be.page_number) AS page_number
            FROM budget_entries be
            JOIN documents d ON d.id = be.document_id
            WHERE be.entity_id = ? AND be.year = ? AND be.flow_type = 'egresos'{ex_sql}
            GROUP BY be.program_code
            ORDER BY vigente DESC
            LIMIT 120
            """,
            (entity_id, year),
        ).fetchall()
    else:
        rows = conn.execute(
            f"""
            SELECT
                be.program_code,
                MAX(be.program_name) AS program_name,
                ROUND(SUM(CASE WHEN be.period = ? THEN be.vigente_gtq ELSE 0.0 END), 2) AS vigente,
                ROUND(
                    SUM(
                        CASE
                            WHEN be.period = ? AND be.spending_class = 'inversion'
                            THEN be.vigente_gtq
                            ELSE 0.0
                        END
                    ),
                    2
                ) AS inv_vigente,
                ROUND(
                    SUM(
                        CASE
                            WHEN be.period = ? AND be.spending_class = 'funcionamiento'
                            THEN be.vigente_gtq
                            ELSE 0.0
                        END
                    ),
                    2
                ) AS fun_vigente,
                ROUND(SUM(be.devengado_gtq), 2) AS dev_ytd,
                ROUND(SUM(be.pagado_gtq), 2) AS pag_ytd,
                MAX(CASE WHEN be.period = ? THEN d.source_url ELSE '' END) AS source_url,
                MIN(CASE WHEN be.period = ? THEN be.page_number ELSE NULL END) AS page_number
            FROM budget_execution_entries be
            JOIN documents d ON d.id = be.document_id
            WHERE be.entity_id = ? AND be.year = ? AND be.flow_type = 'egresos'{ex_sql}
            GROUP BY be.program_code
            ORDER BY vigente DESC
            LIMIT 120
            """,
            (
                latest_period,
                latest_period,
                latest_period,
                latest_period,
                latest_period,
                entity_id,
                year,
            ),
        ).fetchall()

    return [
        {
            "program_code": str(r["program_code"]),
            "program_name": str(r["program_name"]),
            "vigente_gtq": float(r["vigente"]),
            "inversion_vigente_gtq": float(r["inv_vigente"]),
            "funcionamiento_vigente_gtq": float(r["fun_vigente"]),
            "inversion_pct": _pct(float(r["inv_vigente"]), float(r["vigente"])),
            "funcionamiento_pct": _pct(float(r["fun_vigente"]), float(r["vigente"])),
            "devengado_ytd_gtq": float(r["dev_ytd"]),
            "pagado_ytd_gtq": float(r["pag_ytd"]),
            "execution_pct": _pct(float(r["dev_ytd"]), float(r["vigente"])),
            "source_url": str(r["source_url"] or ""),
            "page_number": int(r["page_number"]) if r["page_number"] is not None else 1,
        }
        for r in rows
    ]


def query_budget_overview(
    conn: sqlite3.Connection,
    entity_id: str,
    year: int | None = None,
    exclude_eemq: bool = False,
) -> dict[str, object]:
    """Devuelve el resumen anual de Presupuesto vs. Ejecución e Inversión."""
    years = _available_years(conn, entity_id)
    if not years:
        return {"entity_id": entity_id, "years": [], "year": None}

    active_year = year if year in years else years[0]
    latest_egr, months_egr = _latest_exec_period(conn, entity_id, active_year, "egresos")
    latest_ing, months_ing = _latest_exec_period(conn, entity_id, active_year, "ingresos")

    egresos = _query_flow_totals(
        conn, entity_id, active_year, "egresos", latest_egr, months_egr, exclude_eemq
    )
    ingresos = _query_flow_totals(
        conn, entity_id, active_year, "ingresos", latest_ing, months_ing, exclude_eemq
    )
    vigente_total = float(egresos["vigente_gtq"])  # type: ignore[arg-type]
    by_class, by_group = _query_spending_breakdown(
        conn, entity_id, active_year, latest_egr, vigente_total, exclude_eemq
    )
    monthly = _query_monthly_series(conn, entity_id, active_year, exclude_eemq)
    programs = _query_programs(conn, entity_id, active_year, latest_egr, exclude_eemq)

    ing_vigente = float(ingresos["vigente_gtq"])  # type: ignore[arg-type]
    by_income_group = query_income_groups(
        conn, entity_id, active_year, latest_ing, ing_vigente, exclude_eemq
    )

    return {
        "entity_id": entity_id,
        "years": years,
        "year": active_year,
        "exclude_eemq": exclude_eemq,
        "egresos": egresos,
        "ingresos": ingresos,
        "by_spending_class": by_class,
        "by_expense_group": by_group,
        "by_income_group": by_income_group,
        "monthly": monthly,
        "programs": programs,
    }
