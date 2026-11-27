// Salarios landing: monthly payroll trend, split by renglón and per-person table.
(function () {
  const { $, esc, num, gtq, compact, periodLabel, api, sourceLink, term, showView, bindPager, renderPager, bindSearch, boot } = window.LAIP;
  const viz = window.LAIP.viz;

  const state = { period: "", periods: [] };
  const pg = { offset: 0, limit: 50, total: 0 };

  function renderTrend() {
    const asc = [...state.periods].reverse();
    $("incomeChart").innerHTML =
      asc.length === 0
        ? '<div class="empty">Esta municipalidad no tiene planillas procesadas.</div>'
        : viz.columnChart(
            asc.map((p) => ({
              values: [p.total_income_gtq],
              tick: viz.yearTick(p.period),
              key: p.period,
              active: p.period === state.period,
              title: periodLabel(p.period),
              val: gtq(p.total_income_gtq),
              sub: `${num(p.entry_count)} pagos a ${num(p.unique_people)} personas · clic para ver este mes`,
            })),
            { fmt: compact, ariaLabel: "Total de ingresos pagados por mes" }
          );
  }

  function renderSummary(data) {
    const t = data.totals || {};
    $("incomeTotals").innerHTML = viz.totals([
      { value: compact(t.total_income_gtq), label: "Total ingreso", sub: `${periodLabel(state.period)} · ${num(t.entry_count)} pagos` },
      { value: compact(t.net_pay_gtq), labelHtml: `${term("liquido", "Líquido")} pagado`, sub: `Descuentos: ${gtq(t.total_deductions_gtq)}` },
      { value: compact(t.dietas_gtq), labelHtml: `${term("dietas", "Dietas")} del Concejo`, sub: `${num(t.unique_people)} personas distintas en el mes` },
      { value: compact(t.viaticos_gtq), label: "Viáticos", sub: periodLabel(state.period) },
    ]);

    const renglones = data.by_renglon || [];
    const prev = $("remunRenglonFilter").value;
    $("remunRenglonFilter").innerHTML =
      '<option value="">Todos los renglones</option>' +
      renglones
        .map((r) => `<option value="${esc(r.renglon)}">${esc(r.renglon)} — ${esc(r.renglon_label)} (${r.entry_count})</option>`)
        .join("");
    $("remunRenglonFilter").value = prev;

    $("renglonBars").innerHTML = viz.hbarList(
      renglones.map((r) => ({
        labelHtml: `<span class="mono">${esc(r.renglon)}</span> ${esc(r.renglon_label)}`,
        sub: `${num(r.entry_count)} pagos`,
        value: r.total_income_gtq,
        valueLabel: compact(r.total_income_gtq),
        key: r.renglon,
      })),
      { clickable: true }
    );

    const names = { planilla: "Planilla de empleados", dietas: "Dietas del Concejo" };
    $("typeSplit").innerHTML = viz.splitBar(
      (data.by_record_type || []).map((r) => ({
        label: `${names[r.record_type] || r.record_type} (${num(r.entry_count)} pagos)`,
        value: r.total_income_gtq,
        valueLabel: gtq(r.total_income_gtq),
      })),
      "Reparto entre planilla y dietas"
    );
  }

  async function loadRows() {
    if (!state.period) {
      $("remunBody").innerHTML = '<tr><td colspan="7" class="empty">Sin datos de remuneraciones</td></tr>';
      $("remunInfo").textContent = "";
      return;
    }
    const data = await api("remunerations", {
      period: state.period,
      record_type: $("remunTypeFilter").value,
      renglon: $("remunRenglonFilter").value,
      q: $("remunSearchInput").value.trim(),
      limit: pg.limit,
      offset: pg.offset,
    });
    pg.total = data.total || 0;
    const items = data.items || [];
    $("remunBody").innerHTML =
      items.length === 0
        ? '<tr><td colspan="7" class="empty">Ninguna fila coincide con esta búsqueda</td></tr>'
        : items
            .map(
              (r) => `
            <tr>
              <td><button class="person-link" onclick="openPersonModal(${Number(r.person_id)})">${esc(r.raw_name)}</button></td>
              <td>
                <span class="badge ${r.record_type === "dietas" ? "warn" : "ok"}">${esc(r.record_type)}</span>
                <span class="mono">${esc(r.renglon)}</span>
                <div class="muted-sm">${esc(r.renglon_label)}</div>
              </td>
              <td>${esc(r.raw_role)}<div class="muted-sm">${esc(r.raw_org_unit)}</div></td>
              <td class="num">${gtq(r.base_salary_gtq)}<div class="muted-sm">Dietas: ${gtq(r.dietas_gtq)}</div></td>
              <td class="num">
                <strong>${gtq(r.total_income_gtq)}</strong>
                ${r.anomaly_summary ? `<div><span class="badge danger" title="${esc(r.anomaly_summary)}">No cuadra</span><div class="muted-sm" style="white-space:normal">${esc(r.anomaly_summary)}</div></div>` : ""}
              </td>
              <td class="num">${gtq(r.net_pay_gtq)}</td>
              <td>${sourceLink(r.source_url, r.page_number)}</td>
            </tr>`
            )
            .join("");
    renderPager("remun", pg, items.length, "pagos", ` · ${periodLabel(data.period)}`);
  }

  async function loadPeriod(period) {
    const data = await api("remunerations/summary", { period });
    state.periods = data.periods || [];
    state.period = data.period || "";
    const opts = state.periods
      .map((p) => `<option value="${esc(p.period)}">${esc(periodLabel(p.period))} (${num(p.entry_count)})</option>`)
      .join("");
    document.querySelectorAll(".period-select").forEach((sel) => {
      sel.innerHTML = opts || '<option value="">Sin meses publicados</option>';
      sel.value = state.period;
    });
    renderTrend();
    renderSummary(data);
    pg.offset = 0;
    await loadRows();
  }

  boot(async () => {
    const refresh = () => {
      pg.offset = 0;
      loadRows();
    };
    document.querySelectorAll(".period-select").forEach((sel) => {
      sel.addEventListener("change", () => loadPeriod(sel.value));
    });
    $("incomeChart").addEventListener("click", (e) => {
      const col = e.target.closest(".col[data-key]");
      if (col) loadPeriod(col.dataset.key);
    });
    $("renglonBars").addEventListener("click", (e) => {
      const bar = e.target.closest(".hbar[data-key]");
      if (!bar) return;
      $("remunRenglonFilter").value = bar.dataset.key;
      showView("personas");
      refresh();
    });
    $("remunTypeFilter").addEventListener("change", refresh);
    $("remunRenglonFilter").addEventListener("change", refresh);
    bindSearch("remunSearchInput", "remunSearchBtn", refresh);
    bindPager("remun", pg, loadRows);
    await loadPeriod("");
  });
})();
