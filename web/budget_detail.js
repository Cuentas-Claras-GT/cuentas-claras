// Budget landing: HTML for the expanded detail of one budget program.
(function () {
  const { esc, gtq } = window.LAIP;

  function renderDetailHtml(detail) {
    const s = detail.summary || {};
    const classRows = (detail.by_spending_class || [])
      .map(
        (c) => `
        <tr>
          <td><span class="badge ${c.spending_class === "inversion" ? "ok" : "warn"}">${esc(c.label)}</span></td>
          <td>${gtq(c.vigente_gtq)}</td>
          <td><strong>${c.pct_of_program}%</strong></td>
          <td>${gtq(c.devengado_ytd_gtq)}</td>
          <td>${c.execution_pct}%</td>
        </tr>`
      )
      .join("");
    const works = (detail.by_work || []).filter(
      (w) =>
        (w.work_code && w.work_code !== "000") ||
        (w.activity_name && w.activity_name !== "SIN ACTIVIDAD") ||
        (w.project_code && w.project_code !== "000")
    );
    const groupRows = (detail.by_group || [])
      .map(
        (g) => `
        <tr>
          <td><span class="mono">${esc(g.expense_group)}00</span> ${esc(g.label)}</td>
          <td>${gtq(g.vigente_gtq)}</td>
          <td><strong>${g.pct_of_program}%</strong></td>
          <td>${gtq(g.devengado_ytd_gtq)}</td>
          <td>${g.execution_pct}%</td>
        </tr>`
      )
      .join("");
    const workSection =
      works.length === 0
        ? ""
        : `
      <h4>Obras, proyectos y actividades dentro del programa</h4>
      <table>
        <thead><tr><th>Obra / Proyecto / Actividad</th><th>Clase</th><th>Vigente</th><th>% del programa</th><th>Gastado (devengado)</th><th>% gastado</th><th>PDF</th></tr></thead>
        <tbody>
          ${works
            .map((w) => {
              const label =
                w.work_code && w.work_code !== "000"
                  ? `<span class="mono">Obra ${esc(w.work_code)}</span> ${esc(w.work_name)}`
                  : w.activity_name && w.activity_name !== "SIN ACTIVIDAD"
                    ? `<span class="mono">Act. ${esc(w.activity_code)}</span> ${esc(w.activity_name)}`
                    : `<span class="mono">Proy. ${esc(w.project_code)}</span> ${esc(w.project_name)}`;
              const clsBadge =
                w.spending_class === "inversion"
                  ? '<span class="badge ok">Inversión</span>'
                  : '<span class="badge warn">Funcionamiento</span>';
              const pdf = w.source_url
                ? `<a class="source-link" href="${esc(w.source_url)}#page=${w.page_number}" target="_blank" rel="noopener">p.${w.page_number}</a>`
                : "-";
              return `<tr><td>${label}</td><td>${clsBadge}</td><td>${gtq(w.vigente_gtq)}</td><td>${w.pct_of_program}%</td><td>${gtq(w.devengado_ytd_gtq)}</td><td>${w.execution_pct}%</td><td>${pdf}</td></tr>`;
            })
            .join("")}
        </tbody>
      </table>`;
    const itemRows = (detail.top_items || [])
      .map((it) => {
        const clsBadge =
          it.spending_class === "inversion"
            ? '<span class="badge ok">Inv.</span>'
            : '<span class="badge warn">Func.</span>';
        const pdf = it.source_url
          ? `<a class="source-link" href="${esc(it.source_url)}#page=${it.page_number}" target="_blank" rel="noopener">p.${it.page_number}</a>`
          : "-";
        return `
        <tr>
          <td><span class="mono">${esc(it.renglon)}</span> ${clsBadge}</td>
          <td>${esc(it.description)}</td>
          <td>${gtq(it.vigente_gtq)}</td>
          <td>${it.pct_of_program}%</td>
          <td>${gtq(it.devengado_ytd_gtq)}</td>
          <td>${pdf}</td>
        </tr>`;
      })
      .join("");

    return `
      <div class="accordion-box">
        <h4>Inversión y funcionamiento en este programa</h4>
        <table>
          <thead><tr><th>Clasificación</th><th>Vigente</th><th>% del programa</th><th>Gastado (devengado)</th><th>% gastado</th></tr></thead>
          <tbody>${classRows}</tbody>
        </table>
        <div class="mini-kpis">
          <div class="mini-card">
            <div class="kpi-label">Salarios y Personal (Grupo 0)</div>
            <div style="font-size:1.15rem;font-weight:700">${s.salaries_pct || 0}%</div>
            <div class="muted-sm">${gtq(s.salaries_vigente_gtq)} vig. · ${gtq(s.salaries_devengado_gtq)} dev.</div>
          </div>
          <div class="mini-card">
            <div class="kpi-label">Obras, Equipo e Inversión (Grupo 3)</div>
            <div style="font-size:1.15rem;font-weight:700;color:var(--ok-text)">${s.investment_phys_pct || 0}%</div>
            <div class="muted-sm">${gtq(s.investment_phys_vigente_gtq)} vig. · ${gtq(s.investment_phys_devengado_gtq)} dev.</div>
          </div>
          <div class="mini-card">
            <div class="kpi-label">Servicios, Insumos y Otros</div>
            <div style="font-size:1.15rem;font-weight:700">${s.other_pct || 0}%</div>
            <div class="muted-sm">${gtq(s.other_vigente_gtq)} vig. · ${gtq(s.other_devengado_gtq)} dev.</div>
          </div>
        </div>
        <h4>Reparto por grupo de gasto</h4>
        <table>
          <thead><tr><th>Grupo</th><th>Vigente</th><th>% del programa</th><th>Gastado (devengado)</th><th>% gastado</th></tr></thead>
          <tbody>${groupRows}</tbody>
        </table>
        ${workSection}
        <h4>Renglones principales</h4>
        <table>
          <thead><tr><th>Renglón</th><th>Descripción</th><th>Vigente</th><th>% del programa</th><th>Gastado (devengado)</th><th>PDF</th></tr></thead>
          <tbody>${itemRows}</tbody>
        </table>
      </div>`;
  }

  window.renderBudgetProgramDetail = renderDetailHtml;
})();
