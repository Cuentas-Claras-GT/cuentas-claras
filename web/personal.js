// Personal landing: headcount trend, org units, turnover and directory search.
(function () {
  const { $, esc, num, periodLabel, api, sourceLink, showView, bindPager, renderPager, bindSearch, boot } = window.LAIP;
  const viz = window.LAIP.viz;
  const TOP_ORGS = 15;
  const LIST_CAP = 100;

  const state = { period: "", periods: [], summary: null, orgs: [], showAllOrgs: false };
  const emp = { offset: 0, limit: 50, total: 0 };

  function personBtn(id, name) {
    return `<button class="person-link" onclick="openPersonModal(${Number(id)})">${esc(name)}</button>`;
  }

  function renderHeadcount() {
    const asc = [...state.periods].reverse();
    $("headcountChart").innerHTML =
      asc.length === 0
        ? '<div class="empty">Esta municipalidad no tiene directorios procesados.</div>'
        : viz.columnChart(
            asc.map((p) => ({
              values: [p.employee_count],
              tick: viz.yearTick(p.period),
              key: p.period,
              active: p.period === state.period,
              title: periodLabel(p.period),
              val: `${num(p.employee_count)} personas`,
              sub: `${num(p.org_unit_count)} dependencias · clic para ver este mes`,
            })),
            { fmt: (v) => num(v), ariaLabel: "Personas en el directorio por mes" }
          );
    const active = state.periods.find((p) => p.period === state.period);
    const s = state.summary;
    $("headcountTotals").innerHTML = viz.totals([
      { value: num(active ? active.employee_count : 0), label: "Personas en el directorio", sub: periodLabel(state.period) },
      { value: num(active ? active.org_unit_count : 0), label: "Dependencias con personal", sub: periodLabel(state.period) },
      { value: num(s.unique_people), label: "Personas distintas", sub: "En todos los meses publicados" },
      { value: num(state.periods.length), label: "Meses con directorio", sub: "Documentos del numeral 03" },
    ]);
    $("sourcePeriodDoc").innerHTML = active
      ? `Documento de ${esc(periodLabel(state.period))}: ${sourceLink(active.source_url, 0, active.title_web || "Ver PDF")}`
      : "Documento del mes seleccionado: —";
  }

  function renderOrgBars() {
    const items = state.showAllOrgs ? state.orgs : state.orgs.slice(0, TOP_ORGS);
    $("orgBars").innerHTML =
      state.orgs.length === 0
        ? '<div class="empty">Sin dependencias para este mes</div>'
        : viz.hbarList(
            items.map((u) => ({ label: u.name, value: u.employee_count, valueLabel: num(u.employee_count), key: u.id })),
            { clickable: true }
          );
    $("orgInfo").textContent = `Se muestran ${items.length} de ${state.orgs.length} dependencias (${periodLabel(state.period)})`;
    $("orgToggle").hidden = state.orgs.length <= TOP_ORGS;
    $("orgToggle").textContent = state.showAllOrgs ? "Ver solo las más grandes" : "Ver todas las dependencias";
  }

  async function loadOrgUnits() {
    const data = await api("org-units", { period: state.period });
    state.orgs = data.items || [];
    $("orgFilter").innerHTML =
      '<option value="">Todas las dependencias</option>' +
      state.orgs.map((u) => `<option value="${u.id}">${esc(u.name)} (${u.employee_count})</option>`).join("");
    renderOrgBars();
  }

  async function loadEmployees() {
    const data = await api("employees", {
      period: state.period,
      q: $("searchInput").value.trim(),
      org_unit_id: $("orgFilter").value,
      limit: emp.limit,
      offset: emp.offset,
    });
    emp.total = data.total || 0;
    const items = data.items || [];
    $("employeesBody").innerHTML =
      items.length === 0
        ? '<tr><td colspan="6" class="empty">Ninguna fila coincide con esta búsqueda</td></tr>'
        : items
            .map(
              (r) => `
            <tr>
              <td>${r.row_number}</td>
              <td>${personBtn(r.person_id, r.raw_name)}</td>
              <td>${esc(r.raw_role)}</td>
              <td>${esc(r.raw_org_unit)}</td>
              <td class="muted-sm">
                ${r.email ? esc(r.email) + "<br>" : ""}
                ${r.phone ? "Tel: " + esc(r.phone) : ""}
                ${r.extension ? " Ext: " + esc(r.extension) : ""}
              </td>
              <td>${sourceLink(r.source_url, r.page_number)}</td>
            </tr>`
            )
            .join("");
    renderPager("emp", emp, items.length, "filas", ` · ${periodLabel(data.period)}`);
  }

  async function setPeriod(period) {
    state.period = period;
    document.querySelectorAll(".period-select").forEach((sel) => {
      sel.value = period;
    });
    emp.offset = 0;
    renderHeadcount();
    await loadOrgUnits();
    await loadEmployees();
  }

  function listRows(rows, colspan, render) {
    return rows.length === 0
      ? `<tr><td colspan="${colspan}" class="empty">Sin registros</td></tr>`
      : rows.slice(0, LIST_CAP).map(render).join("");
  }

  function capNote(id, rows) {
    $(id).textContent =
      rows.length > LIST_CAP ? `Se muestran las primeras ${LIST_CAP} de ${num(rows.length)} filas.` : "";
  }

  function roleCell(role, org) {
    return `${esc(role)}<div class="muted-sm">${esc(org)}</div>`;
  }

  async function loadTurnover() {
    const fromP = $("fromPeriodSelect").value;
    const toP = $("toPeriodSelect").value;
    if (!fromP || !toP) {
      $("turnoverVisual").innerHTML = '<div class="empty">Se necesitan al menos dos meses para comparar.</div>';
      return;
    }
    const data = await api("turnover", { from_period: fromP, to_period: toP });
    const s = data.summary;
    const stayed = Math.max(0, s.from_count - s.exited_count);
    $("turnoverVisual").innerHTML = `
      <div class="chart-card">
        <p class="label">De ${esc(periodLabel(fromP))} a ${esc(periodLabel(toP))}</p>
        ${viz.hbarList([
          { label: `Personas en ${periodLabel(fromP)}`, sub: "Mes inicial", value: s.from_count, valueLabel: num(s.from_count), cls: "s2" },
          { label: "Siguen en el directorio", sub: "Están en los dos meses", value: stayed, valueLabel: num(stayed) },
          { label: "Ingresos", sub: "Solo están en el mes final", value: s.entered_count, valueLabel: "+" + num(s.entered_count), cls: "s1" },
          { label: "Salidas", sub: "Solo están en el mes inicial", value: s.exited_count, valueLabel: "−" + num(s.exited_count), cls: "s2" },
          { label: "Cambios de cargo o dependencia", sub: "Entre quienes siguen", value: s.changed_count, valueLabel: num(s.changed_count) },
          { label: `Personas en ${periodLabel(toP)}`, sub: "Mes final", value: s.to_count, valueLabel: num(s.to_count), cls: "s2" },
        ])}
      </div>`;

    const row = (r) => `
      <tr>
        <td>${personBtn(r.person_id, r.raw_name)}</td>
        <td>${roleCell(r.raw_role, r.raw_org_unit)}</td>
        <td>${sourceLink(r.source_url, r.page_number, "p." + r.page_number)}</td>
      </tr>`;
    const entered = data.entered || [];
    const exited = data.exited || [];
    const changed = data.changed || [];
    $("enteredBody").innerHTML = listRows(entered, 3, row);
    $("exitedBody").innerHTML = listRows(exited, 3, row);
    $("changedBody").innerHTML = listRows(
      changed,
      4,
      (c) => `
      <tr>
        <td>${personBtn(c.person_id, c.raw_name)}</td>
        <td>${roleCell(c.from_role, c.from_org_unit)}</td>
        <td>${roleCell(c.to_role, c.to_org_unit)}</td>
        <td>${sourceLink(c.source_url, c.page_number, "p." + c.page_number)}</td>
      </tr>`
    );
    capNote("enteredNote", entered);
    capNote("exitedNote", exited);
    capNote("changedNote", changed);
  }

  function bindEvents() {
    document.querySelectorAll(".period-select").forEach((sel) => {
      sel.addEventListener("change", () => setPeriod(sel.value));
    });
    $("headcountChart").addEventListener("click", (e) => {
      const col = e.target.closest(".col[data-key]");
      if (col) setPeriod(col.dataset.key);
    });
    $("orgBars").addEventListener("click", (e) => {
      const bar = e.target.closest(".hbar[data-key]");
      if (!bar) return;
      $("orgFilter").value = bar.dataset.key;
      emp.offset = 0;
      showView("directorio");
      loadEmployees();
    });
    $("orgToggle").addEventListener("click", () => {
      state.showAllOrgs = !state.showAllOrgs;
      renderOrgBars();
    });
    const search = () => {
      emp.offset = 0;
      loadEmployees();
    };
    bindSearch("searchInput", "searchBtn", search);
    $("orgFilter").addEventListener("change", search);
    bindPager("emp", emp, loadEmployees);
    $("compareBtn").addEventListener("click", loadTurnover);
  }

  boot(async () => {
    bindEvents();
    state.summary = await api("summary");
    state.periods = state.summary.periods || [];
    const opts = state.periods
      .map((p) => `<option value="${esc(p.period)}">${esc(periodLabel(p.period))} (${num(p.employee_count)})</option>`)
      .join("");
    document.querySelectorAll(".period-select").forEach((sel) => {
      sel.innerHTML = opts || '<option value="">Sin meses publicados</option>';
    });
    const asc = [...state.periods].reverse();
    const cmpOpts = asc.map((p) => `<option value="${esc(p.period)}">${esc(periodLabel(p.period))}</option>`).join("");
    $("fromPeriodSelect").innerHTML = cmpOpts;
    $("toPeriodSelect").innerHTML = cmpOpts;
    if (asc.length >= 2) {
      $("fromPeriodSelect").value = asc[0].period;
      $("toPeriodSelect").value = asc[asc.length - 1].period;
    }
    await Promise.all([setPeriod(state.periods.length > 0 ? state.periods[0].period : ""), loadTurnover()]);
  });
})();
