// Budget landing: execution meter, totals panel, class split and monthly chart.
(function () {
  const { $, esc, num, gtq, compact, periodLabel, sourceLink, term } = window.LAIP;
  const viz = window.LAIP.viz;

  function pctOf(part, whole) {
    return whole > 0 ? (Number(part || 0) / Number(whole)) * 100 : 0;
  }

  window.renderBudgetSummary = function renderBudgetSummary(data) {
    const egr = data.egresos || {};
    const ing = data.ingresos || {};
    const months = Number(egr.months_covered || 0);
    const paidPct = pctOf(egr.pagado_ytd_gtq, egr.vigente_gtq);

    $("budgetMeter").innerHTML = `
      <p class="label">Presupuesto ${data.year} · ${months} de 12 meses publicados</p>
      ${viz.meter(
        egr.execution_pct,
        `${num(egr.execution_pct, 1)}% gastado`,
        [{ pct: paidPct, label: `Pagado ${num(paidPct, 1)}%` }],
        `Se gastó el ${num(egr.execution_pct, 1)}% del presupuesto vigente`
      )}
      <p style="margin:14px 0 0">De cada Q 100 del presupuesto vigente, <strong>Q ${num(egr.execution_pct, 2)}</strong> ya se gastaron (devengado) y <strong>Q ${num(paidPct, 2)}</strong> ya se pagaron.</p>`;

    $("budgetTotals").innerHTML = viz.totals([
      {
        value: compact(egr.vigente_gtq),
        labelHtml: `Presupuesto ${term("vigente", "vigente")}`,
        sub: `Inicial ${compact(egr.asignado_gtq)} · modificaciones ${compact(egr.modificado_gtq)}`,
      },
      {
        value: compact(egr.devengado_ytd_gtq),
        labelHtml: `Gastado hasta hoy (${term("devengado", "devengado")})`,
        sub: `${num(egr.execution_pct, 1)}% del vigente`,
      },
      {
        value: compact(egr.pagado_ytd_gtq),
        labelHtml: `Ya ${term("pagado", "pagado")}`,
        sub: `${num(paidPct, 1)}% del vigente`,
      },
      {
        value: compact(ing.devengado_ytd_gtq),
        labelHtml: `Ingresos recibidos (${term("percibido", "percibido")})`,
        sub: `${num(ing.execution_pct, 1)}% de ${compact(ing.vigente_gtq)} previstos`,
      },
    ]);

    $("budgetClassSplit").innerHTML = viz.splitBar(
      (data.by_spending_class || []).map((c) => ({
        label: c.label,
        value: Number(c.vigente_gtq || 0),
        valueLabel: gtq(c.vigente_gtq),
      })),
      "Reparto del presupuesto vigente entre funcionamiento e inversión"
    );

    const monthly = data.monthly || [];
    $("budgetMonthlyChart").innerHTML = viz.columnChart(
      monthly.map((m) => ({
        values: [Number(m.egresos_devengado_gtq || 0), Number(m.ingresos_percibido_gtq || 0)],
        tick: periodLabel(m.period).slice(0, 3),
        title: periodLabel(m.period),
        val: `Gastado: ${gtq(m.egresos_devengado_gtq)}`,
        sub: `Ingresos: ${gtq(m.ingresos_percibido_gtq)}`,
      })),
      { fmt: compact, height: 280, ariaLabel: "Gasto e ingreso por mes" }
    );

    $("budgetMonthlyBody").innerHTML =
      monthly.length === 0
        ? '<tr><td colspan="6" class="empty">Sin ejecución mensual publicada</td></tr>'
        : monthly
            .map(
              (m) => `
            <tr>
              <td>${esc(periodLabel(m.period))}</td>
              <td class="num">${gtq(m.egresos_vigente_gtq)}</td>
              <td class="num"><strong>${gtq(m.egresos_devengado_gtq)}</strong></td>
              <td class="num">${gtq(m.egresos_pagado_gtq)}</td>
              <td class="num">${gtq(m.ingresos_percibido_gtq)}</td>
              <td>${m.egresos_source_url ? sourceLink(m.egresos_source_url, 0, "Gastos") : ""}${m.egresos_source_url && m.ingresos_source_url ? " · " : ""}${m.ingresos_source_url ? sourceLink(m.ingresos_source_url, 0, "Ingresos") : ""}</td>
            </tr>`
            )
            .join("");

    const last = monthly[monthly.length - 1];
    $("budgetSourceDocs").innerHTML = last
      ? `Documentos de ${esc(periodLabel(last.period))}: ${sourceLink(last.egresos_source_url, 0, "ejecución de gastos")} · ${sourceLink(last.ingresos_source_url, 0, "ejecución de ingresos")}`
      : "Documentos del último mes publicado: —";
  };
})();
