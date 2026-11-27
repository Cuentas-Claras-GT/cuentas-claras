// Transparencia landing: audit findings (data that does not add up) and page boot.
(function () {
  const { $, esc, num, periodLabel, api, sourceLink, bindPager, renderPager, bindSearch, boot } = window.LAIP;
  const viz = window.LAIP.viz;

  const SEVERITY = { high: ["danger", "Alta"], medium: ["warn", "Media"], low: ["", "Baja"] };
  const VERIFICATION = {
    verified_official_error: ["ok", "Confirmado en el PDF"],
    suspected_ocr_error: ["warn", "Posible error de lectura"],
    needs_human_review: ["warn", "Requiere revisión manual"],
  };

  const pg = { offset: 0, limit: 50, total: 0 };

  function severityInfo(severity) {
    return SEVERITY[severity] || ["", String(severity || "-")];
  }

  function renderTypes(types) {
    const sel = $("findingTypeFilter");
    const prev = sel.value;
    sel.innerHTML =
      '<option value="">Todos los tipos</option>' +
      types.map((t) => `<option value="${esc(t.finding_type)}">${esc(t.label)} (${num(t.count)})</option>`).join("");
    sel.value = prev;

    const total = types.reduce((a, t) => a + t.count, 0);
    const high = types.filter((t) => t.severity === "high").reduce((a, t) => a + t.count, 0);
    $("findingsTotals").innerHTML = viz.totals([
      { value: num(total), label: "Diferencias detectadas", sub: "Cada una con enlace a su PDF" },
      { value: num(types.length), label: "Tipos de revisión con resultados", sub: "Aritmética y coherencia" },
      { value: num(high), label: "De severidad alta", sub: "Según el tipo de revisión" },
    ]);
    $("findingsBars").innerHTML = viz.hbarList(
      types.map((t) => ({
        label: t.label,
        sub: `Severidad ${severityInfo(t.severity)[1].toLowerCase()}`,
        value: t.count,
        valueLabel: num(t.count),
        key: t.finding_type,
        active: t.finding_type === prev,
      })),
      { clickable: true }
    );
  }

  async function fetchFindings() {
    const data = await api("audit-findings", {
      finding_type: $("findingTypeFilter").value,
      period: $("findingPeriodFilter").value.trim(),
      limit: pg.limit,
      offset: pg.offset,
    });
    pg.total = data.total || 0;
    renderTypes(data.by_type || []);

    const items = data.items || [];
    $("findingsBody").innerHTML =
      items.length === 0
        ? '<tr><td colspan="6" class="empty">Ninguna diferencia coincide con este filtro</td></tr>'
        : items
            .map((f) => {
              const [sevClass, sevLabel] = severityInfo(f.severity);
              const ver = VERIFICATION[f.verification_status];
              const score = f.verification_score != null ? ` (${Math.round(f.verification_score * 100)}%)` : "";
              const verBadge = ver ? `<div style="margin-top:4px"><span class="badge ${ver[0]}">${ver[1]}${score}</span></div>` : "";
              const who = f.person_id
                ? `<button class="person-link" onclick="openPersonModal(${Number(f.person_id)})">${esc(f.person_name)}</button>`
                : `<strong>${esc(f.title_web)}</strong>`;
              return `
              <tr>
                <td><span class="badge ${sevClass}">${esc(sevLabel)}</span>${verBadge}</td>
                <td>${esc(f.finding_label)}<div class="muted-sm">Numeral ${esc(f.numeral)} · ${esc(periodLabel(f.period))}</div></td>
                <td>${who}<div class="muted-sm">${esc(f.title_web)}</div></td>
                <td>${esc(f.summary)}</td>
                <td class="muted-sm">Esperado: <strong>${esc(f.expected_value)}</strong><br>Reportado: <strong>${esc(f.reported_value)}</strong></td>
                <td>${sourceLink(f.source_url, f.page_number)}</td>
              </tr>`;
            })
            .join("");
    renderPager("findings", pg, items.length, "diferencias");
  }

  async function loadAlerts() {
    const summary = await api("summary");
    $("alertsBox").innerHTML = (summary.alerts || [])
      .map(
        (a) => `<div class="notice"><strong>Aviso sobre un documento:</strong> ${esc(a.title_web)} — ${esc(a.message)} ${sourceLink(a.source_url, 0, "Ver PDF")}</div>`
      )
      .join("");
  }

  boot(async () => {
    const refresh = () => {
      pg.offset = 0;
      return fetchFindings();
    };
    $("findingTypeFilter").addEventListener("change", refresh);
    bindSearch("findingPeriodFilter", "findingFilterBtn", refresh);
    $("findingsBars").addEventListener("click", (e) => {
      const bar = e.target.closest(".hbar[data-key]");
      if (!bar) return;
      const sel = $("findingTypeFilter");
      sel.value = sel.value === bar.dataset.key ? "" : bar.dataset.key;
      refresh();
    });
    bindPager("findings", pg, fetchFindings);
    await Promise.all([window.loadDocumentsView(), fetchFindings(), loadAlerts()]);
  });
})();
