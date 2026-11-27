// Home page: live headline figures for the selected entity.
(function () {
  const { $, esc, num, compact, periodLabel, api, pageHref, boot } = window.LAIP;

  function example(text, href, figure) {
    return `<li><a href="${href}">${esc(text)}</a><strong>${esc(figure)}</strong></li>`;
  }

  // Each request settles on its own, so one missing numeral does not blank the page.
  async function safe(path, params) {
    try {
      return await api(path, params);
    } catch {
      return null;
    }
  }

  boot(async () => {
    const [summary, remun, budget, findings] = await Promise.all([
      safe("summary"),
      safe("remunerations/summary"),
      safe("budget/overview"),
      safe("audit-findings", { limit: 1 }),
    ]);

    const rows = [];
    const latest = summary && summary.periods && summary.periods[0];
    if (latest) {
      $("cardPersonal").textContent = `${num(latest.employee_count)} personas`;
      rows.push(
        example(
          `Personas en el directorio de ${periodLabel(latest.period)}`,
          pageHref("personal.html"),
          num(latest.employee_count)
        )
      );
    } else {
      $("cardPersonal").textContent = "Sin datos publicados";
    }

    const totals = remun && remun.period ? remun.totals : null;
    if (totals) {
      $("cardSalarios").textContent = compact(totals.total_income_gtq);
      rows.push(
        example(
          `Total pagado en planilla y dietas en ${periodLabel(remun.period)}`,
          pageHref("salarios.html"),
          compact(totals.total_income_gtq)
        )
      );
    } else {
      $("cardSalarios").textContent = "Sin datos publicados";
    }

    if (budget && budget.year) {
      const egr = budget.egresos || {};
      $("cardPresupuesto").textContent = compact(egr.vigente_gtq);
      rows.push(
        example(`Presupuesto vigente de ${budget.year}`, pageHref("presupuesto.html"), compact(egr.vigente_gtq)),
        example(
          `Parte del presupuesto ${budget.year} que ya se gastó (${egr.months_covered || 0} meses)`,
          pageHref("presupuesto.html"),
          `${num(egr.execution_pct, 1)}%`
        )
      );
    } else {
      $("cardPresupuesto").textContent = "Sin datos publicados";
    }

    if (summary) {
      $("cardTransparencia").textContent = `${num(summary.documents_count)} documentos`;
      rows.push(
        example(
          "Documentos oficiales descargados y revisados",
          pageHref("transparencia.html"),
          num(summary.documents_count)
        )
      );
    } else {
      $("cardTransparencia").textContent = "Sin datos publicados";
    }
    if (findings && findings.by_type) {
      const count = findings.by_type.reduce((a, t) => a + t.count, 0);
      rows.push(
        example(
          "Datos que no cuadran dentro de los propios documentos",
          pageHref("transparencia.html", "#hallazgos"),
          num(count)
        )
      );
    }

    $("homeExamples").innerHTML =
      rows.join("") || "<li><span>Esta municipalidad todavía no tiene documentos procesados.</span></li>";
  });
})();
