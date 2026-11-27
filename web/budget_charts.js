// Budget landing: income vs. expense chart, program treemap and year timeline.
(function () {
  const cState = { metric: "vigente", overview: null, onYear: null, onProgram: null };

  const { esc, gtq } = window.LAIP;

  function programColor(p) {
    const inv = Number(p.inversion_pct || 0);
    const code = String(p.program_code || "");
    if (inv >= 50) return { color: "#2e8b57", group: "Inversión y obras" };
    if (code === "45") return { color: "#1a9bb0", group: "Empresa eléctrica (EEMQ)" };
    if (code === "01" || code === "99") return { color: "#7a5ea8", group: "Administración central" };
    if (["41", "38", "39", "40"].includes(code)) return { color: "#e8891c", group: "Servicios y seguridad" };
    return { color: "#c94f4f", group: "Desarrollo social y otros" };
  }

  function squarify(items, x, y, w, h) {
    const total = items.reduce((acc, it) => acc + it.value, 0);
    if (total <= 0 || items.length === 0) return [];
    const scaled = items.map((it) => ({ ...it, area: (it.value / total) * w * h }));
    const rects = [];

    function worst(row, side) {
      if (row.length === 0 || side <= 0) return Infinity;
      const sum = row.reduce((a, b) => a + b.area, 0);
      const maxA = Math.max(...row.map((r) => r.area));
      const minA = Math.min(...row.map((r) => r.area));
      const s2 = side * side;
      return Math.max((s2 * maxA) / (sum * sum), (sum * sum) / (s2 * minA));
    }

    function layoutRow(row, rx, ry, rw, rh) {
      const sum = row.reduce((a, b) => a + b.area, 0);
      if (rw >= rh) {
        const colW = rh > 0 ? sum / rh : 0;
        let cy = ry;
        row.forEach((it) => {
          const itemH = colW > 0 ? it.area / colW : 0;
          rects.push({ ...it, x: rx, y: cy, w: colW, h: itemH });
          cy += itemH;
        });
        return [rx + colW, ry, Math.max(0, rw - colW), rh];
      }
      const rowH = rw > 0 ? sum / rw : 0;
      let cx = rx;
      row.forEach((it) => {
        const itemW = rowH > 0 ? it.area / rowH : 0;
        rects.push({ ...it, x: cx, y: ry, w: itemW, h: rowH });
        cx += itemW;
      });
      return [rx, ry + rowH, rw, Math.max(0, rh - rowH)];
    }

    let remaining = [...scaled];
    let rx = x;
    let ry = y;
    let rw = w;
    let rh = h;
    let row = [];
    while (remaining.length > 0) {
      const next = remaining[0];
      const side = Math.min(rw, rh);
      if (row.length === 0 || worst([...row, next], side) <= worst(row, side)) {
        row.push(next);
        remaining.shift();
      } else {
        [rx, ry, rw, rh] = layoutRow(row, rx, ry, rw, rh);
        row = [];
      }
    }
    if (row.length > 0) layoutRow(row, rx, ry, rw, rh);
    return rects;
  }

  function renderIncomeExpenseSvg(data) {
    const isExec = cState.metric === "ejecutado";
    const ingList = (data.by_income_group || [])
      .map((g) => ({
        name: g.label,
        val: isExec ? Number(g.percibido_ytd_gtq || 0) : Number(g.vigente_gtq || 0),
        vig: Number(g.vigente_gtq || 0),
        exec: Number(g.percibido_ytd_gtq || 0),
        pctExec: Number(g.execution_pct || 0),
      }))
      .filter((g) => g.val > 0);
    const expList = (data.programs || [])
      .map((p) => ({
        code: p.program_code,
        name: p.program_name,
        val: isExec ? Number(p.devengado_ytd_gtq || 0) : Number(p.vigente_gtq || 0),
        vig: Number(p.vigente_gtq || 0),
        exec: Number(p.devengado_ytd_gtq || 0),
        pctExec: Number(p.execution_pct || 0),
      }))
      .filter((p) => p.val > 0);

    const ingTotal = ingList.reduce((a, b) => a + b.val, 0);
    const expTotal = expList.reduce((a, b) => a + b.val, 0);
    const maxTotal = Math.max(ingTotal, expTotal, 1);
    const W = 900;
    const H = 370;
    const maxBarH = 310;
    const bottomY = 345;
    const ingH = (ingTotal / maxTotal) * maxBarH;
    const expH = (expTotal / maxTotal) * maxBarH;
    const ingTop = bottomY - ingH;
    const expTop = bottomY - expH;

    const ingExecTotal = Number((data.ingresos || {}).devengado_ytd_gtq || 0);
    const expExecTotal = Number((data.egresos || {}).devengado_ytd_gtq || 0);
    const ingInnerH = Math.min(ingH, (ingExecTotal / maxTotal) * maxBarH * 0.92 + 24);
    const expInnerH = Math.min(expH, (expExecTotal / maxTotal) * maxBarH * 0.92 + 24);

    let ingBlocks = "";
    let cy = ingTop;
    ingList.forEach((it) => {
      const bh = Math.max(1.5, (it.val / Math.max(ingTotal, 1)) * ingH);
      const pct = ((it.val / Math.max(ingTotal, 1)) * 100).toFixed(1);
      const label = bh >= 22 ? `<rect x="26" y="${cy + bh / 2 - 10}" width="${Math.min(315, it.name.length * 7.1 + 14)}" height="20" rx="2" fill="#3a6bb5"></rect><text x="33" y="${cy + bh / 2 + 4}" fill="#fff" font-size="11.5" font-weight="600">${esc(it.name.slice(0, 40))} (${pct}%)</text>` : "";
      ingBlocks += `<g class="chart-hover" data-title="${esc(it.name)}" data-val="${gtq(it.val)}" data-sub="Vigente: ${gtq(it.vig)} · Percibido: ${gtq(it.exec)} (${it.pctExec}%)"><rect x="18" y="${cy}" width="352" height="${bh}" fill="url(#hatchBlue)" stroke="#2f5a9e" stroke-width="1"/>${label}</g>`;
      cy += bh;
    });

    let expBlocks = "";
    cy = expTop;
    expList.forEach((it) => {
      const bh = Math.max(1.5, (it.val / Math.max(expTotal, 1)) * expH);
      const pct = ((it.val / Math.max(expTotal, 1)) * 100).toFixed(1);
      const txt = `${it.name.slice(0, 38)} (${pct}%)`;
      const tw = Math.min(325, txt.length * 6.8 + 14);
      const label = bh >= 21 ? `<rect x="${874 - tw}" y="${cy + bh / 2 - 10}" width="${tw}" height="20" rx="2" fill="#a87a3d"></rect><text x="${874 - tw + 7}" y="${cy + bh / 2 + 4}" fill="#fff" font-size="11.5" font-weight="600">${esc(txt)}</text>` : "";
      expBlocks += `<g class="chart-hover chart-prog-click" data-prog="${esc(it.code)}" data-title="${esc(it.code + " " + it.name)}" data-val="${gtq(it.val)}" data-sub="Vigente: ${gtq(it.vig)} · Devengado: ${gtq(it.exec)} (${it.pctExec}%)"><rect x="530" y="${cy}" width="352" height="${bh}" fill="url(#hatchGold)" stroke="#8c622b" stroke-width="1"/>${label}</g>`;
      cy += bh;
    });

    return `
      <svg viewBox="0 0 ${W} ${H}" width="100%" style="display:block;overflow:visible;">
        <defs>
          <pattern id="hatchBlue" width="6" height="6" patternTransform="rotate(45 0 0)" patternUnits="userSpaceOnUse">
            <rect width="6" height="6" fill="#d9e5f7"></rect>
            <line x1="0" y1="0" x2="0" y2="6" stroke="#4a77be" stroke-width="2.2"></line>
          </pattern>
          <pattern id="hatchGold" width="6" height="6" patternTransform="rotate(45 0 0)" patternUnits="userSpaceOnUse">
            <rect width="6" height="6" fill="#f3e9d8"></rect>
            <line x1="0" y1="0" x2="0" y2="6" stroke="#b38447" stroke-width="2.2"></line>
          </pattern>
        </defs>
        <polygon points="370,${ingTop} 398,${bottomY - ingInnerH - 18} 398,${bottomY - 18} 370,${bottomY}" fill="#648dcf" stroke="#2f5a9e" stroke-width="1"/>
        <rect x="398" y="${bottomY - ingInnerH - 18}" width="40" height="${ingInnerH}" fill="url(#hatchBlue)" stroke="#2f5a9e" stroke-width="1" class="chart-hover" data-title="Ingresos recibidos en el año" data-val="${gtq(ingExecTotal)}" data-sub="Total recaudado a la fecha"/>
        <polygon points="530,${expTop} 502,${bottomY - expInnerH - 18} 502,${bottomY - 18} 530,${bottomY}" fill="#b68a51" stroke="#8c622b" stroke-width="1"/>
        <rect x="462" y="${bottomY - expInnerH - 18}" width="40" height="${expInnerH}" fill="url(#hatchGold)" stroke="#8c622b" stroke-width="1" class="chart-hover" data-title="Gastado en el año (devengado)" data-val="${gtq(expExecTotal)}" data-sub="Total ejecutado a la fecha"/>
        ${ingBlocks}
        ${expBlocks}
        <text x="18" y="20" fill="#2f5a9e" font-size="11.5" font-weight="700">Total Ingresos: ${gtq(ingTotal)}</text>
        <text x="882" y="20" text-anchor="end" fill="#8c622b" font-size="11.5" font-weight="700">Total Gastos: ${gtq(expTotal)}</text>
      </svg>`;
  }

  function renderTreemapSvg(data) {
    const isExec = cState.metric === "ejecutado";
    const items = (data.programs || [])
      .map((p) => {
        const meta = programColor(p);
        const value = isExec ? Number(p.devengado_ytd_gtq || 0) : Number(p.vigente_gtq || 0);
        return {
          code: p.program_code,
          name: p.program_name,
          value,
          vig: Number(p.vigente_gtq || 0),
          exec: Number(p.devengado_ytd_gtq || 0),
          pctExec: Number(p.execution_pct || 0),
          invPct: Number(p.inversion_pct || 0),
          color: meta.color,
          group: meta.group,
        };
      })
      .filter((p) => p.value > 0)
      .sort((a, b) => b.value - a.value);

    const total = items.reduce((a, b) => a + b.value, 0);
    const byGrp = new Map();
    items.forEach((it) => {
      const slot = byGrp.get(it.group) || { group: it.group, color: it.color, value: 0 };
      slot.value += it.value;
      byGrp.set(it.group, slot);
    });
    const summaryGroups = [...byGrp.values()].sort((a, b) => b.value - a.value);

    const W = 900;
    let barX = 0;
    let summaryBar = "";
    summaryGroups.forEach((g) => {
      const sw = (g.value / Math.max(total, 1)) * W;
      const pct = ((g.value / Math.max(total, 1)) * 100).toFixed(1);
      const topLabel = sw >= 85 ? `<text x="${barX + 2}" y="13" fill="#314050" font-size="11">${esc(g.group.slice(0, Math.floor(sw / 6.5)))}</text>` : "";
      const pctLabel = sw >= 44 ? `<text x="${barX + 5}" y="33" fill="#fff" font-size="11.5" font-weight="700">${pct} %</text>` : "";
      summaryBar += `<g class="chart-hover" data-title="${esc(g.group)}" data-val="${gtq(g.value)}" data-sub="${pct}% del total">${topLabel}<rect x="${barX}" y="18" width="${Math.max(1, sw - 2)}" height="21" fill="${g.color}"/>${pctLabel}</g>`;
      barX += sw;
    });

    const rects = squarify(items, 0, 52, W, 390);
    const boxes = rects
      .map((r) => {
        const pct = ((r.value / Math.max(total, 1)) * 100).toFixed(1);
        const bw = Math.max(1, r.w - 2);
        const bh = Math.max(1, r.h - 2);
        let textHtml = "";
        if (bw >= 72 && bh >= 42) {
          const fs = Math.max(10.5, Math.min(22, Math.sqrt(bw * bh) / 9));
          const maxChars = Math.max(8, Math.floor((bw - 12) / (fs * 0.56)));
          const words = r.name.split(" ");
          const lines = [];
          let line = "";
          words.forEach((w) => {
            if ((line + " " + w).trim().length <= maxChars) {
              line = (line + " " + w).trim();
            } else {
              if (line) lines.push(line);
              line = w;
            }
          });
          if (line) lines.push(line);
          const maxLines = Math.max(1, Math.min(4, Math.floor((bh - 18) / (fs * 1.2))));
          const shown = lines.slice(0, maxLines);
          const startY = r.y + bh / 2 - ((shown.length - 1) * fs * 1.15) / 2;
          textHtml = shown
            .map((ln, idx) => `<text x="${r.x + bw / 2}" y="${startY + idx * fs * 1.18}" text-anchor="middle" fill="#fff" font-size="${fs.toFixed(1)}" font-weight="600">${esc(ln)}</text>`)
            .join("");
          if (bh >= 64) {
            textHtml += `<text x="${r.x + bw / 2}" y="${startY + shown.length * fs * 1.18 + 2}" text-anchor="middle" fill="rgba(255,255,255,0.88)" font-size="10.5" font-weight="700">${pct}%</text>`;
          }
        }
        return `<g class="chart-hover chart-prog-click" style="cursor:pointer" tabindex="0" role="button" aria-label="${esc(r.name)}: ${pct}% del gasto" data-prog="${esc(r.code)}" data-title="${esc(r.code + " " + r.name)}" data-val="${gtq(r.value)} (${pct}%)" data-sub="Inv: ${r.invPct}% · Vig: ${gtq(r.vig)} · Gastado: ${r.pctExec}% (clic para abrir el detalle)">
          <rect x="${r.x + 1}" y="${r.y + 1}" width="${bw}" height="${bh}" fill="${r.color}" rx="2"/>
          ${textHtml}
        </g>`;
      })
      .join("");

    return `<svg viewBox="0 0 ${W} 448" width="100%" style="display:block;" role="img" aria-label="Reparto del gasto por programa">${summaryBar}${boxes}</svg>`;
  }

  function renderTimeline(years, activeYear) {
    const asc = [...years].sort((a, b) => a - b);
    return `
      <div class="chart-controls-bar">
        <div style="display:flex;align-items:center;gap:10px;">
          <label for="budgetChartMetricSelect" class="label" style="margin:0">Cantidades</label>
          <select id="budgetChartMetricSelect">
            <option value="vigente" ${cState.metric === "vigente" ? "selected" : ""}>Presupuesto vigente</option>
            <option value="ejecutado" ${cState.metric === "ejecutado" ? "selected" : ""}>Gastado e ingresado hasta hoy</option>
          </select>
        </div>
        <div class="year-timeline">
          <div class="year-timeline-line"></div>
          ${asc
            .map(
              (y) => `
            <button class="year-node ${y === activeYear ? "active" : ""}" data-year="${y}" aria-label="Ver el año ${y}" ${y === activeYear ? 'aria-current="true"' : ""}>
              ${y === activeYear ? `<span class="year-badge">${y}</span>` : ""}
              <span class="year-dot"></span>
              <span class="year-label">${y}</span>
            </button>`
            )
            .join("")}
        </div>
      </div>`;
  }

  function bindEvents(wrap) {
    wrap.querySelectorAll(".chart-prog-click").forEach((el) => {
      const open = () => {
        if (cState.onProgram && el.dataset.prog) cState.onProgram(el.dataset.prog);
      };
      el.addEventListener("click", open);
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          open();
        }
      });
    });

    const metricSel = wrap.querySelector("#budgetChartMetricSelect");
    if (metricSel) {
      metricSel.addEventListener("change", (e) => {
        cState.metric = e.target.value;
        draw();
      });
    }

    wrap.querySelectorAll(".year-node").forEach((btn) => {
      btn.addEventListener("click", () => {
        const y = Number(btn.dataset.year);
        if (cState.onYear && y && y !== cState.overview.year) cState.onYear(y);
      });
    });
  }

  function draw() {
    const wrap = document.getElementById("budgetChartsWrap");
    if (!wrap || !cState.overview || !cState.overview.year) {
      if (wrap) wrap.innerHTML = "";
      return;
    }
    const data = cState.overview;
    const timelineHtml = renderTimeline(data.years || [], data.year);
    wrap.innerHTML = `
      <div class="chart-card">
        <h3 class="chart-title">Ingresos y gastos municipales (${data.year})</h3>
        <div class="chart-legend-row">
          <span>INGRESOS (${cState.metric === "ejecutado" ? "RECIBIDOS HASTA HOY" : "PRESUPUESTADOS"})</span>
          <span>GASTOS (${cState.metric === "ejecutado" ? "GASTADOS HASTA HOY" : "PRESUPUESTADOS"})</span>
        </div>
        ${renderIncomeExpenseSvg(data)}
        ${timelineHtml}
      </div>
      <div class="chart-card">
        <h3 class="chart-title">¿A qué programas va el gasto?</h3>
        <p class="muted-sm" style="text-align:center;margin:0 0 10px">La barra superior agrupa los programas por tipo. Cada bloque es un programa; su tamaño es su parte del gasto.</p>
        ${renderTreemapSvg(data)}
      </div>`;
    bindEvents(wrap);
  }

  window.renderBudgetCharts = function renderBudgetCharts(overviewData, onSelectYear, onSelectProgram) {
    cState.overview = overviewData;
    cState.onYear = onSelectYear;
    cState.onProgram = onSelectProgram;
    draw();
  };
})();
