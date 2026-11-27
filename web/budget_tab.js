// Budget landing controller: overview load, tables, program accordion and entries.
(function () {
  const { $, esc, num, gtq, api, sourceLink, showView, bindPager, renderPager, bindSearch, boot } = window.LAIP;

  const bState = { year: "", overview: null, openKeys: new Set(), detailCache: new Map() };
  const pg = { offset: 0, limit: 50, total: 0 };

  function barHtml(pct, isInv) {
    const w = Math.max(0, Math.min(100, Number(pct || 0)));
    return `<div class="progress-track"><div class="progress-fill ${isInv ? "inv" : ""}" style="width:${w}%"></div></div>`;
  }

  function isExcludeEemq() {
    return $("budgetExcludeEemq").checked;
  }

  function eemqParam() {
    return isExcludeEemq() ? "1" : "0";
  }

  function classBadge(spendingClass, label) {
    return `<span class="badge ${spendingClass === "inversion" ? "ok" : "warn"}">${esc(label)}</span>`;
  }

  function renderOverview(data) {
    bState.overview = data;
    const years = data.years || [];
    const sel = $("budgetYearSelect");
    sel.innerHTML =
      years.length === 0
        ? '<option value="">Sin datos</option>'
        : years.map((y) => `<option value="${y}">${y}</option>`).join("");
    bState.year = data.year ? String(data.year) : "";
    sel.value = bState.year;

    const hasData = Boolean(data.year);
    $("budgetEmpty").hidden = hasData;
    $("budgetContent").hidden = !hasData;
    sel.disabled = !hasData;
    $("budgetExcludeEemq").disabled = !hasData;
    if (!hasData) return;

    window.renderBudgetSummary(data);

    $("budgetClassBody").innerHTML = (data.by_spending_class || [])
      .map(
        (c) => `
        <tr>
          <td>${classBadge(c.spending_class, c.label)}</td>
          <td class="num">${gtq(c.vigente_gtq)}</td>
          <td class="num"><strong>${num(c.pct_of_vigente, 1)}%</strong></td>
          <td class="num">${gtq(c.devengado_ytd_gtq)}</td>
          <td><strong>${num(c.execution_pct, 1)}%</strong>${barHtml(c.execution_pct, c.spending_class === "inversion")}</td>
        </tr>`
      )
      .join("");

    const groups = data.by_expense_group || [];
    const grpSel = $("budgetGroupFilter");
    const prevGrp = grpSel.value;
    grpSel.innerHTML =
      '<option value="">Todos los grupos de gasto</option>' +
      groups.map((g) => `<option value="${esc(g.expense_group)}">${esc(g.expense_group)} — ${esc(g.label)}</option>`).join("");
    grpSel.value = prevGrp;

    $("budgetGroupBody").innerHTML = groups
      .map(
        (g) => `
        <tr>
          <td><span class="mono">${esc(g.expense_group)}00</span> ${esc(g.label)}</td>
          <td class="num">${gtq(g.vigente_gtq)}</td>
          <td class="num">${num(g.pct_of_vigente, 1)}%</td>
          <td class="num">${gtq(g.devengado_ytd_gtq)}</td>
          <td><strong>${num(g.execution_pct, 1)}%</strong>${barHtml(g.execution_pct, g.expense_group === "3")}</td>
        </tr>`
      )
      .join("");

    renderPrograms();
    window.renderBudgetCharts(
      data,
      (selectedYear) => loadOverview(String(selectedYear)),
      (programCode) => openProgramFromChart(programCode)
    );
  }

  function cacheKey(programCode) {
    return `${bState.year}|${eemqParam()}|${programCode}`;
  }

  async function ensureProgramDetail(programCode) {
    const key = cacheKey(programCode);
    if (bState.detailCache.has(key)) return;
    try {
      const detail = await api("budget/program-detail", {
        year: bState.year,
        program_code: programCode,
        exclude_eemq: eemqParam(),
      });
      bState.detailCache.set(key, detail);
    } catch (err) {
      bState.detailCache.set(key, { error: err.message });
    }
    renderPrograms();
  }

  async function openProgramFromChart(programCode) {
    if (!programCode) return;
    showView("programas");
    bState.openKeys.add(programCode);
    renderPrograms();
    await ensureProgramDetail(programCode);
    const btn = document.querySelector(`.accordion-btn[data-prog="${CSS.escape(programCode)}"]`);
    if (btn) {
      btn.scrollIntoView({ behavior: "smooth", block: "start" });
      btn.focus({ preventScroll: true });
    }
  }

  function detailHtml(key) {
    const cached = bState.detailCache.get(cacheKey(key));
    if (!cached) return '<div class="muted-sm">Se carga el desglose…</div>';
    if (cached.error) return `<div class="notice error">${esc(cached.error)}</div>`;
    return window.renderBudgetProgramDetail(cached);
  }

  function renderPrograms() {
    if (!bState.overview) return;
    const clsFilter = $("budgetClassFilter").value;
    const programs = (bState.overview.programs || []).filter((p) => {
      if (clsFilter === "inversion") return (p.inversion_vigente_gtq || 0) > 0;
      if (clsFilter === "funcionamiento") return (p.funcionamiento_vigente_gtq || 0) > 0;
      return true;
    });
    $("budgetProgramsBody").innerHTML =
      programs.length === 0
        ? '<tr><td colspan="6" class="empty">Ningún programa coincide con este filtro</td></tr>'
        : programs
            .map((p) => {
              const key = String(p.program_code || "");
              const isOpen = bState.openKeys.has(key);
              const compBadges = [
                p.inversion_pct > 0 ? `<span class="badge ok">Inversión ${p.inversion_pct}%</span>` : "",
                p.funcionamiento_pct > 0 ? `<span class="badge warn">Funcionamiento ${p.funcionamiento_pct}%</span>` : "",
              ]
                .filter(Boolean)
                .join(" ");
              const detailRow = isOpen ? `<tr class="accordion-row"><td colspan="6">${detailHtml(key)}</td></tr>` : "";
              return `
              <tr>
                <td>
                  <button class="accordion-btn" data-prog="${esc(key)}" aria-expanded="${isOpen}" aria-label="${isOpen ? "Cerrar" : "Abrir"} el detalle de ${esc(p.program_name)}">${isOpen ? "▼" : "▶"}</button>
                  <span class="mono">${esc(key)}</span> ${esc(p.program_name)}
                </td>
                <td>${compBadges || "-"}</td>
                <td class="num">${gtq(p.vigente_gtq)}</td>
                <td class="num">${gtq(p.devengado_ytd_gtq)}</td>
                <td><strong>${num(p.execution_pct, 1)}%</strong>${barHtml(p.execution_pct, p.inversion_pct >= 50)}</td>
                <td>${p.source_url ? sourceLink(p.source_url, p.page_number, "p." + p.page_number) : "-"}</td>
              </tr>${detailRow}`;
            })
            .join("");
  }

  async function toggleProgramAccordion(btn) {
    const programCode = btn.dataset.prog || "";
    if (bState.openKeys.has(programCode)) {
      bState.openKeys.delete(programCode);
      renderPrograms();
      return;
    }
    bState.openKeys.add(programCode);
    renderPrograms();
    await ensureProgramDetail(programCode);
  }

  async function fetchEntries() {
    if (!bState.year) return;
    const data = await api("budget/entries", {
      year: bState.year,
      flow_type: $("budgetFlowFilter").value,
      spending_class: $("budgetClassFilter").value,
      group: $("budgetGroupFilter").value,
      q: $("budgetSearchInput").value.trim(),
      limit: pg.limit,
      offset: pg.offset,
      exclude_eemq: eemqParam(),
    });
    pg.total = data.total || 0;
    const items = data.items || [];
    $("budgetEntriesBody").innerHTML =
      items.length === 0
        ? '<tr><td colspan="7" class="empty">Ninguna partida coincide con esta búsqueda</td></tr>'
        : items
            .map((r) => {
              const code = r.account_code
                ? `<span class="mono">${esc(r.account_code)}</span>`
                : `<span class="mono">${esc(r.renglon)}</span> · <span class="muted-sm">${esc(r.funding_source)}</span>`;
              const hierarchy = r.program_code
                ? `${esc(r.program_code)} ${esc(r.program_name)}${r.work_code && r.work_code !== "000" ? `<div class="muted-sm">Obra ${esc(r.work_code)}: ${esc(r.work_name)}</div>` : ""}`
                : esc(r.funding_source || "-");
              return `
              <tr>
                <td>${code}</td>
                <td>${hierarchy}</td>
                <td>${esc(r.description)}</td>
                <td class="num">${gtq(r.vigente_gtq)}</td>
                <td class="num">${gtq(r.devengado_gtq)}</td>
                <td class="num">${gtq(r.saldo_disponible_gtq)}</td>
                <td>${sourceLink(r.source_url, r.page_number, "p." + r.page_number)}</td>
              </tr>`;
            })
            .join("");
    renderPager("budget", pg, items.length, "partidas", ` · ${window.LAIP.periodLabel(data.period)}`);
  }

  async function loadOverview(yearOverride) {
    bState.openKeys.clear();
    bState.detailCache.clear();
    const data = await api("budget/overview", { exclude_eemq: eemqParam(), year: yearOverride });
    renderOverview(data);
    pg.offset = 0;
    await fetchEntries();
  }

  // Event handlers run outside boot(), so they report failures themselves.
  function guard(fn) {
    return (...args) => Promise.resolve(fn(...args)).catch((err) => window.LAIP.showError(err.message));
  }

  boot(async () => {
    const refreshEntries = guard(() => {
      pg.offset = 0;
      return fetchEntries();
    });
    $("budgetProgramsBody").addEventListener("click", (e) => {
      const btn = e.target.closest(".accordion-btn");
      if (btn) toggleProgramAccordion(btn);
    });
    $("budgetYearSelect").addEventListener("change", guard((e) => loadOverview(e.target.value)));
    $("budgetExcludeEemq").addEventListener("change", guard(() => loadOverview(bState.year)));
    $("budgetFlowFilter").addEventListener("change", refreshEntries);
    $("budgetGroupFilter").addEventListener("change", refreshEntries);
    $("budgetClassFilter").addEventListener("change", () => {
      renderPrograms();
      refreshEntries();
    });
    bindSearch("budgetSearchInput", "budgetSearchBtn", refreshEntries);
    bindPager("budget", pg, guard(fetchEntries));
    await loadOverview("");
  });
})();
