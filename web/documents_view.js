// Transparencia landing: document inventory, read status and publication delay.
(function () {
  const { $, esc, num, periodLabel, api, sourceLink, bindPager, renderPager } = window.LAIP;
  const viz = window.LAIP.viz;
  const DAY_MS = 86400000;

  const NUMERAL_NAMES = {
    "03": "Directorio de empleados",
    "04": "Remuneraciones",
    "07": "Presupuesto",
    "08": "Ejecución presupuestaria",
  };
  const STATUS = {
    parsed: ["ok", "Leído"],
    needs_ocr: ["warn", "Escaneado, requiere OCR"],
  };

  const pg = { offset: 0, limit: 50, total: 0 };
  let docs = [];

  function statusInfo(status) {
    return STATUS[status] || ["", `Sin leer (${status || "sin estado"})`];
  }

  // Days between the last day of the reported month and the declared publication date.
  function delayDays(d) {
    if (!d.year || !d.month || !d.published_at) return null;
    const published = new Date(d.published_at);
    if (Number.isNaN(published.getTime())) return null;
    const periodEnd = Date.UTC(d.year, d.month, 0);
    return Math.round((published.getTime() - periodEnd) / DAY_MS);
  }

  function median(values) {
    if (values.length === 0) return 0;
    const sorted = [...values].sort((a, b) => a - b);
    const mid = Math.floor(sorted.length / 2);
    return sorted.length % 2 ? sorted[mid] : Math.round((sorted[mid - 1] + sorted[mid]) / 2);
  }

  function groupBy(items, keyFn) {
    const map = new Map();
    items.forEach((it) => {
      const key = keyFn(it);
      if (!map.has(key)) map.set(key, []);
      map.get(key).push(it);
    });
    return map;
  }

  function numeralLabel(numeral) {
    return NUMERAL_NAMES[numeral] ? `${numeral} · ${NUMERAL_NAMES[numeral]}` : numeral;
  }

  function renderInventory() {
    const byNumeral = [...groupBy(docs, (d) => d.numeral).entries()].sort((a, b) => a[0].localeCompare(b[0]));
    const byStatus = [...groupBy(docs, (d) => d.parse_status).entries()];
    const rows = docs.reduce((a, d) => a + Number(d.row_count || 0), 0);
    const mismatches = docs.filter((d) => d.discrepancy).length;

    $("docTotals").innerHTML = viz.totals([
      { value: num(docs.length), label: "Documentos descargados", sub: "Cada uno con su huella SHA-256" },
      { value: num((groupBy(docs, (d) => d.parse_status).get("parsed") || []).length), label: "Documentos leídos", sub: "Sus filas están en tablas" },
      { value: num(rows), label: "Filas extraídas", sub: "Cada una con enlace a su página" },
      { value: num(mismatches), label: "Documentos con una diferencia anotada", sub: "Entre el título del portal y el período dentro del PDF" },
    ]);
    $("docNumeralBars").innerHTML = viz.hbarList(
      byNumeral.map(([numeral, list]) => ({
        label: numeralLabel(numeral),
        value: list.length,
        valueLabel: num(list.length),
        key: numeral,
      })),
      { clickable: true }
    );
    $("docStatusSplit").innerHTML = viz.splitBar(
      byStatus.map(([status, list]) => ({
        label: statusInfo(status)[1],
        value: list.length,
        valueLabel: `${num(list.length)} documentos`,
      })),
      "Documentos por estado de lectura"
    );
    $("docNumeralFilter").innerHTML =
      '<option value="">Todos los numerales</option>' +
      byNumeral.map(([numeral]) => `<option value="${esc(numeral)}">${esc(numeralLabel(numeral))}</option>`).join("");
  }

  function renderTable() {
    const numeral = $("docNumeralFilter").value;
    const filtered = numeral ? docs.filter((d) => d.numeral === numeral) : docs;
    pg.total = filtered.length;
    const items = filtered.slice(pg.offset, pg.offset + pg.limit);
    $("documentsBody").innerHTML =
      items.length === 0
        ? '<tr><td colspan="9" class="empty">Sin documentos descargados</td></tr>'
        : items
            .map((d) => {
              const [cls, label] = statusInfo(d.parse_status);
              const days = delayDays(d);
              return `
              <tr>
                <td class="mono">${esc(d.numeral)}</td>
                <td>${esc(d.title_web)}</td>
                <td>${esc(d.period_inside_pdf || "-")}</td>
                <td>${esc((d.published_at || "-").slice(0, 16).replace("T", " "))}<div class="muted-sm">Capturado: ${esc((d.captured_at || "-").slice(0, 10))}</div></td>
                <td class="num">${days === null ? "—" : num(days)}</td>
                <td><span class="badge ${cls}">${esc(label)}</span></td>
                <td class="num">${num(d.row_count)}</td>
                <td>
                  <div class="mono" title="${esc(d.sha256)}">${esc((d.sha256 || "").slice(0, 16))}…</div>
                  ${d.discrepancy ? `<div class="muted-sm"><span class="badge warn">Difiere</span> ${esc(d.discrepancy)}</div>` : ""}
                </td>
                <td>${sourceLink(d.source_url, 0, "Abrir PDF")}</td>
              </tr>`;
            })
            .join("");
    renderPager("doc", pg, items.length, "documentos");
  }

  // States when most documents share one declared publication month (bulk upload).
  function renderDelayCaveat(measured) {
    const byMonth = groupBy(measured, (x) => String(x.doc.published_at).slice(0, 7));
    const [month, list] = [...byMonth.entries()].sort((a, b) => b[1].length - a[1].length)[0];
    const share = list.length / measured.length;
    $("delayCaveat").innerHTML =
      share < 0.5 || measured.length < 6
        ? ""
        : `<div class="notice"><strong>Lea esta gráfica con cuidado.</strong> El portal oficial declara ${esc(periodLabel(month))} como fecha de publicación de ${num(list.length)} de ${num(measured.length)} documentos. Cuando muchos documentos de meses distintos comparten una fecha, esa fecha puede corresponder a una carga en bloque en el portal. En ese caso los días mostrados miden la distancia a esa carga y no confirman cuándo se publicó cada documento por primera vez.</div>`;
  }

  function renderDelays() {
    const measured = docs.map((d) => ({ doc: d, days: delayDays(d) })).filter((x) => x.days !== null);
    if (measured.length === 0) {
      $("delayChart").innerHTML = '<div class="empty">Ningún documento tiene mes reportado y fecha de publicación para medir.</div>';
      $("delayTotals").innerHTML = "";
      $("delayNumeralBars").innerHTML = "";
      return;
    }
    renderDelayCaveat(measured);
    const key = (x) => `${x.doc.year}-${String(x.doc.month).padStart(2, "0")}`;
    const byPeriod = [...groupBy(measured, key).entries()].sort((a, b) => a[0].localeCompare(b[0]));
    $("delayChart").innerHTML = viz.columnChart(
      byPeriod.map(([period, list]) => {
        const days = list.map((x) => x.days);
        return {
          values: [Math.max(0, median(days))],
          tick: viz.yearTick(period),
          title: `Documentos de ${periodLabel(period)}`,
          val: `Mediana: ${num(median(days))} días`,
          sub: `${list.length} documentos · de ${num(Math.min(...days))} a ${num(Math.max(...days))} días`,
        };
      }),
      { fmt: (v) => `${num(v)} d`, ariaLabel: "Mediana de días hasta la publicación por mes reportado" }
    );
    const all = measured.map((x) => x.days);
    $("delayTotals").innerHTML = viz.totals([
      { value: `${num(median(all))} días`, label: "Mediana hasta publicar", sub: "La mitad de los documentos tardó menos" },
      { value: `${num(Math.min(...all))} días`, label: "Menor tiempo registrado", sub: "Entre el fin del mes y la publicación" },
      { value: `${num(Math.max(...all))} días`, label: "Mayor tiempo registrado", sub: "Entre el fin del mes y la publicación" },
      { value: num(measured.length), label: "Documentos medidos", sub: `${num(docs.length - measured.length)} sin mes o sin fecha` },
    ]);
    const byNumeral = [...groupBy(measured, (x) => x.doc.numeral).entries()].sort((a, b) => a[0].localeCompare(b[0]));
    $("delayNumeralBars").innerHTML = viz.hbarList(
      byNumeral.map(([numeral, list]) => {
        const med = median(list.map((x) => x.days));
        return { label: numeralLabel(numeral), sub: `${list.length} documentos`, value: Math.max(0, med), valueLabel: `${num(med)} días` };
      })
    );
  }

  window.loadDocumentsView = async function loadDocumentsView() {
    docs = (await api("documents")).items || [];
    renderInventory();
    renderDelays();
    renderTable();
    const refilter = () => {
      pg.offset = 0;
      renderTable();
    };
    $("docNumeralFilter").addEventListener("change", refilter);
    $("docNumeralBars").addEventListener("click", (e) => {
      const bar = e.target.closest(".hbar[data-key]");
      if (!bar) return;
      $("docNumeralFilter").value = bar.dataset.key;
      refilter();
      $("documentsBody").closest(".table-wrap").scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
    bindPager("doc", pg, renderTable);
  };
})();
