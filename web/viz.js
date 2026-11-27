// Small chart helpers that return HTML strings. Hover tooltips work on any
// element with class "chart-hover" and data-title / data-val / data-sub.
(function () {
  const { esc } = window.LAIP;

  function niceMax(value) {
    if (value <= 0) return 1;
    const pow = 10 ** Math.floor(Math.log10(value));
    const m = value / pow;
    const step = m <= 1 ? 1 : m <= 2 ? 2 : m <= 2.5 ? 2.5 : m <= 5 ? 5 : 10;
    return step * pow;
  }

  // points: [{ label, values: [n, ...], tick, key, title, val, sub, active }]
  // opts: { fmt, height, ariaLabel }
  function columnChart(points, opts = {}) {
    if (points.length === 0) return '<div class="empty">Sin datos para graficar</div>';
    const fmt = opts.fmt || ((v) => String(v));
    const W = 900;
    const H = opts.height || 300;
    const padL = 74;
    const padT = 12;
    const padB = 30;
    const innerW = W - padL - 6;
    const innerH = H - padT - padB;
    const max = niceMax(Math.max(...points.flatMap((p) => p.values), 1));
    const step = innerW / points.length;
    const series = points[0].values.length;
    const groupW = Math.min(64, step * 0.78);
    const barW = groupW / series;

    let grid = "";
    for (let i = 0; i <= 4; i += 1) {
      const y = padT + innerH - (i / 4) * innerH;
      grid += `<line class="grid-line" x1="${padL}" x2="${W - 6}" y1="${y}" y2="${y}"/><text class="axis-text" x="${padL - 8}" y="${y + 4}" text-anchor="end">${esc(fmt((max * i) / 4))}</text>`;
    }

    const cols = points
      .map((p, idx) => {
        const x0 = padL + idx * step;
        const gx = x0 + (step - groupW) / 2;
        const bars = p.values
          .map((v, s) => {
            const h = Math.max(0, (v / max) * innerH);
            return `<rect class="bar s${s}" x="${gx + s * barW}" y="${padT + innerH - h}" width="${Math.max(1, barW - (series > 1 ? 1 : 0))}" height="${h}"/>`;
          })
          .join("");
        const tick = p.tick
          ? `<text class="axis-text" x="${x0 + step / 2}" y="${H - 8}" text-anchor="middle">${esc(p.tick)}</text>`
          : "";
        const keyAttr = p.key !== undefined ? ` data-key="${esc(p.key)}" tabindex="0" role="button"` : "";
        return `<g class="col chart-hover ${p.active ? "active" : ""}"${keyAttr} aria-label="${esc(p.title)}: ${esc(p.val)}" data-title="${esc(p.title)}" data-val="${esc(p.val)}" data-sub="${esc(p.sub || "")}"><rect class="hit" x="${x0}" y="${padT}" width="${step}" height="${innerH}" fill="transparent"/>${bars}${tick}</g>`;
      })
      .join("");

    return `<div class="chart"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(opts.ariaLabel || "Gráfica de columnas")}">${grid}${cols}</svg></div>`;
  }

  // Marks January as the year tick so monthly series stay readable.
  function yearTick(period) {
    const s = String(period || "");
    return s.endsWith("-01") ? s.slice(0, 4) : "";
  }

  // items: [{ label, sub, value, valueLabel, key, cls, title }]
  function hbarList(items, opts = {}) {
    if (items.length === 0) return '<div class="empty">Sin datos</div>';
    const max = Math.max(...items.map((i) => i.value), 1);
    const tag = opts.clickable ? "button" : "div";
    return `<ul class="hbars">${items
      .map((it) => {
        const width = Math.max(0, (it.value / max) * 100);
        const keyAttr = opts.clickable ? ` type="button" data-key="${esc(it.key)}"` : "";
        return `<li><${tag} class="hbar ${it.active ? "active" : ""}"${keyAttr}>
          <span class="hbar-label">${it.labelHtml || esc(it.label)}${it.sub ? `<small>${esc(it.sub)}</small>` : ""}</span>
          <span class="hbar-track"><span class="hbar-fill ${it.cls || ""}" style="width:${width.toFixed(2)}%"></span></span>
          <span class="hbar-value">${esc(it.valueLabel)}</span>
        </${tag}></li>`;
      })
      .join("")}</ul>`;
  }

  // marks: [{ pct, label }]
  function meter(pct, fillLabel, marks = [], ariaLabel = "") {
    const w = Math.max(0, Math.min(100, Number(pct || 0)));
    const markHtml = marks
      .map((m) => `<div class="meter-mark" style="left:${Math.max(0, Math.min(100, m.pct))}%"><span>${esc(m.label)}</span></div>`)
      .join("");
    return `<div class="meter" role="img" aria-label="${esc(ariaLabel)}"><div class="meter-fill" style="width:${w}%">${esc(fillLabel)}</div>${markHtml}</div><div class="meter-scale"><span>0%</span><span>100%</span></div>`;
  }

  // parts: [{ label, value, valueLabel }]
  function splitBar(parts, ariaLabel = "") {
    const total = parts.reduce((a, p) => a + p.value, 0);
    if (total <= 0) return '<div class="empty">Sin datos</div>';
    const segs = parts
      .map((p, i) => {
        const share = (p.value / total) * 100;
        return `<div class="split-seg s${i} chart-hover" style="flex:${p.value} 0 0" data-title="${esc(p.label)}" data-val="${esc(p.valueLabel)}" data-sub="${share.toFixed(1)}% del total">${share >= 9 ? share.toFixed(1) + "%" : ""}</div>`;
      })
      .join("");
    const legend = parts
      .map((p, i) => `<span><i class="s${i}"></i><strong>${esc(p.label)}</strong>: ${esc(p.valueLabel)} (${((p.value / total) * 100).toFixed(1)}%)</span>`)
      .join("");
    return `<div class="split" role="img" aria-label="${esc(ariaLabel)}">${segs}</div><div class="legend">${legend}</div>`;
  }

  // parts: [{ value, label, sub }]
  function totals(parts) {
    return `<div class="totals">${parts
      .map((p) => `<div class="total"><div class="total-value">${esc(p.value)}</div><div class="total-label">${p.labelHtml || esc(p.label)}</div>${p.sub ? `<div class="total-sub">${esc(p.sub)}</div>` : ""}</div>`)
      .join("")}</div>`;
  }

  // Document-level tooltip for every ".chart-hover" element.
  document.addEventListener("DOMContentLoaded", () => {
    const tip = document.createElement("div");
    tip.className = "chart-tooltip";
    document.body.appendChild(tip);
    const find = (e) => (e.target instanceof Element ? e.target.closest(".chart-hover") : null);
    document.addEventListener("mousemove", (e) => {
      const el = find(e);
      if (!el) {
        tip.style.display = "none";
        return;
      }
      tip.innerHTML = `<strong>${esc(el.dataset.title)}</strong><div>${esc(el.dataset.val)}</div><small>${esc(el.dataset.sub || "")}</small>`;
      tip.style.display = "block";
      tip.style.left = `${Math.max(8, Math.min(window.innerWidth - tip.offsetWidth - 8, e.clientX + 14))}px`;
      tip.style.top = `${Math.min(window.innerHeight - tip.offsetHeight - 8, e.clientY + 14)}px`;
    });
    // Keyboard activation for clickable chart columns.
    document.addEventListener("keydown", (e) => {
      if ((e.key === "Enter" || e.key === " ") && e.target instanceof Element && e.target.matches(".col[data-key]")) {
        e.preventDefault();
        e.target.dispatchEvent(new MouseEvent("click", { bubbles: true }));
      }
    });
  });

  window.LAIP.viz = { columnChart, yearTick, hbarList, meter, splitBar, totals, niceMax };
})();
