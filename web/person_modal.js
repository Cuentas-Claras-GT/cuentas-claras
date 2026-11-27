// Person record modal. It builds its own markup, so any page can call
// window.openPersonModal(personId) after loading common.js.
(function () {
  const { esc, gtq, api, sourceLink, periodLabel, term } = window.LAIP;
  let lastFocus = null;

  function ensureModal() {
    let modal = document.getElementById("personModal");
    if (modal) return modal;
    modal = document.createElement("div");
    modal.id = "personModal";
    modal.className = "modal hidden";
    modal.setAttribute("role", "dialog");
    modal.setAttribute("aria-modal", "true");
    modal.setAttribute("aria-labelledby", "personModalTitle");
    modal.innerHTML = `
      <div class="modal-backdrop" data-close></div>
      <div class="modal-content">
        <div class="modal-header">
          <div>
            <div class="label">Ficha de persona</div>
            <h2 id="personModalTitle"></h2>
            <div id="personModalSubtitle" class="muted-sm"></div>
          </div>
          <button id="personModalClose" data-close>Cerrar</button>
        </div>
        <div id="personModalBody" class="modal-body"></div>
      </div>`;
    document.body.appendChild(modal);
    modal.addEventListener("click", (e) => {
      if (e.target instanceof Element && e.target.closest("[data-close]")) closeModal();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeModal();
    });
    return modal;
  }

  function closeModal() {
    const modal = document.getElementById("personModal");
    if (!modal || modal.classList.contains("hidden")) return;
    modal.classList.add("hidden");
    if (lastFocus instanceof HTMLElement) lastFocus.focus();
  }

  window.openPersonModal = async function openPersonModal(personId) {
    const modal = ensureModal();
    const title = document.getElementById("personModalTitle");
    const subtitle = document.getElementById("personModalSubtitle");
    const body = document.getElementById("personModalBody");
    lastFocus = document.activeElement;

    title.textContent = "Cargando ficha…";
    subtitle.textContent = "";
    body.innerHTML = '<div class="empty">Se consulta el historial en el directorio y en las remuneraciones…</div>';
    modal.classList.remove("hidden");
    document.getElementById("personModalClose").focus();

    let data;
    try {
      data = await api("person", { person_id: personId });
      if (data.error || !data.person) throw new Error(data.error || "No hay ficha para esta persona");
    } catch (err) {
      title.textContent = "Ficha no disponible";
      body.innerHTML = `<div class="notice error">${esc(err.message)}</div>`;
      return;
    }

    const p = data.person;
    const t = data.totals;
    title.textContent = p.normalized_name;
    subtitle.textContent = `Aparece en documentos desde ${periodLabel(p.first_seen_period)} hasta ${periodLabel(p.last_seen_period)} · registro #${p.id}`;

    const remRows = (data.remuneration_history || [])
      .map(
        (r) => `
      <tr>
        <td>${esc(periodLabel(r.period))}</td>
        <td>
          <span class="badge ${r.record_type === "dietas" ? "warn" : "ok"}">${esc(r.record_type)}</span>
          <span class="mono">${esc(r.renglon)}</span>
          <div class="muted-sm">${esc(r.renglon_label)}</div>
        </td>
        <td>${esc(r.raw_role)}<div class="muted-sm">${esc(r.raw_org_unit)}</div></td>
        <td class="num">${gtq(r.base_salary_gtq)}<div class="muted-sm">Dietas: ${gtq(r.dietas_gtq)}</div></td>
        <td class="num"><strong>${gtq(r.total_income_gtq)}</strong></td>
        <td class="num">${gtq(r.net_pay_gtq)}</td>
        <td>${sourceLink(r.source_url, r.page_number, "p." + r.page_number)}</td>
      </tr>`
      )
      .join("");

    const dirRows = (data.directory_history || [])
      .map(
        (d) => `
      <tr>
        <td>${esc(periodLabel(d.period))}</td>
        <td>${esc(d.raw_role)}</td>
        <td>${esc(d.raw_org_unit)}</td>
        <td class="muted-sm">${esc(d.email || d.phone || "-")}</td>
        <td>${sourceLink(d.source_url, d.page_number, "p." + d.page_number)}</td>
      </tr>`
      )
      .join("");

    body.innerHTML = `
      ${window.LAIP.viz.totals([
        { value: String(t.directory_periods), label: "Meses en el directorio", sub: "Numeral 03" },
        { value: String(t.remuneration_records), label: "Pagos registrados", sub: "Numeral 04" },
        { value: gtq(t.total_income_gtq), label: "Ingreso acumulado", sub: "Suma de todos los meses publicados" },
        { value: gtq(t.total_net_pay_gtq), labelHtml: `${term("liquido", "Líquido")} acumulado`, sub: "Después de descuentos" },
      ])}
      <h3>Pagos que aparecen en las planillas (numeral 04)</h3>
      <div class="table-wrap"><table>
        <thead><tr><th>Mes</th><th>Tipo / renglón</th><th>Cargo / dependencia</th><th class="num">Base / dietas</th><th class="num">Total ingreso</th><th class="num">Líquido</th><th>PDF</th></tr></thead>
        <tbody>${remRows || '<tr><td colspan="7" class="empty">Sin registros en el numeral 04</td></tr>'}</tbody>
      </table></div>
      <h3>Cargos que aparecen en el directorio (numeral 03)</h3>
      <div class="table-wrap"><table>
        <thead><tr><th>Mes</th><th>Cargo</th><th>Dependencia</th><th>Contacto</th><th>PDF</th></tr></thead>
        <tbody>${dirRows || '<tr><td colspan="5" class="empty">Sin registros en el numeral 03</td></tr>'}</tbody>
      </table></div>`;
  };
})();
