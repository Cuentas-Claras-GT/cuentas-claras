// National coverage dashboard across all registered municipalities.
(function () {
  const { $, esc, num, boot } = window.LAIP;
  const viz = window.LAIP.viz;

  const STATUS_META = {
    actualizada: ["ok", "Actualizada"],
    sin_procesar: ["warn", "Subida sin procesar"],
    desactualizada: ["", "Desactualizada (< 2025)"],
    sin_datos: ["danger", "Sin datos en portal"],
  };

  let allEntities = [];

  function renderTotals(data) {
    const s = data.summary || {};
    $("covTotals").innerHTML = viz.totals([
      { value: num(data.total_entities), label: "Municipalidades", sub: "Registradas en la base" },
      { value: num(s.actualizada), label: "Actualizadas", sub: "Datos 2025–2026 y ≥35% leídos" },
      { value: num(s.sin_procesar), label: "Subidas sin procesar", sub: "Hay archivos, falta OCR/lectura" },
      { value: num(s.desactualizada), label: "Desactualizadas", sub: "Solo años anteriores a 2025" },
      { value: num(s.sin_datos), label: "Sin datos en portal", sub: "0 documentos descubiertos" },
    ]);
  }

  function populateProviderFilter(entities) {
    const providers = [...new Set(entities.map((e) => e.provider_id).filter(Boolean))].sort();
    $("covProviderFilter").innerHTML =
      '<option value="">Todos los proveedores</option>' +
      providers.map((p) => `<option value="${esc(p)}">${esc(p)}</option>`).join("");
  }

  function renderTable() {
    const q = ($("covSearch").value || "").trim().toLowerCase();
    const status = $("covStatusFilter").value;
    const provider = $("covProviderFilter").value;

    const filtered = allEntities.filter((e) => {
      if (status && e.status !== status) return false;
      if (provider && e.provider_id !== provider) return false;
      if (q && !e.name.toLowerCase().includes(q) && !e.entity_id.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });

    $("covCount").textContent = `Mostrando ${num(filtered.length)} de ${num(allEntities.length)} municipalidades`;

    $("covBody").innerHTML =
      filtered.length === 0
        ? '<tr><td colspan="9" class="empty">Ninguna municipalidad coincide con los filtros.</td></tr>'
        : filtered
            .map((e) => {
              const [cls, label] = STATUS_META[e.status] || ["", e.status];
              const detailHref = `transparencia.html?entidad=${encodeURIComponent(e.entity_id)}`;
              return `
                <tr>
                  <td><a href="${detailHref}">${esc(e.name)}</a></td>
                  <td class="mono">${esc(e.provider_id)}</td>
                  <td><span class="badge ${cls}">${esc(label)}</span></td>
                  <td class="num">${e.latest_year ? esc(e.latest_year) : "—"}</td>
                  <td class="num">${num(e.total_docs)}</td>
                  <td class="num">${num(e.parsed_docs)} (${num(e.parsed_pct, 1)}%)</td>
                  <td class="num">${num(e.needs_ocr_docs)}</td>
                  <td class="num">${num(e.error_docs)}</td>
                  <td><a class="source-link" href="${esc(e.portal_url)}" target="_blank" rel="noopener">Abrir portal</a></td>
                </tr>`;
            })
            .join("");
  }

  boot(async () => {
    const res = await fetch("/api/coverage");
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);

    allEntities = data.entities || [];
    renderTotals(data);
    populateProviderFilter(allEntities);
    renderTable();

    $("covSearch").addEventListener("input", renderTable);
    $("covStatusFilter").addEventListener("change", renderTable);
    $("covProviderFilter").addEventListener("change", renderTable);
  });
})();
