// Shared helpers for every landing: formatting, API access, entity selection,
// header and navigation, question tabs, glossary popovers and pagination.
(function () {
  const DEFAULT_ENTITY = "gt-muni-quetzaltenango";
  const STORAGE_KEY = "laip.entidad";
  const MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

  const PAGES = [
    { id: "home", href: "index.html", label: "Inicio" },
    { id: "personal", href: "personal.html", label: "Personal" },
    { id: "salarios", href: "salarios.html", label: "Salarios" },
    { id: "presupuesto", href: "presupuesto.html", label: "Presupuesto" },
    { id: "transparencia", href: "transparencia.html", label: "Transparencia" },
    { id: "cobertura", href: "cobertura.html", label: "Cobertura" },
  ];

  const GLOSSARY = {
    numeral: ["Numeral", "Cada categoría de información que el artículo 10 del Decreto 57-2008 (Ley de Acceso a la Información Pública) obliga a publicar. Ejemplo: el numeral 03 es el directorio de empleados."],
    renglon: ["Renglón", "Código del clasificador presupuestario que indica el tipo de gasto. En personal, indica el tipo de contratación."],
    "011": ["Renglón 011", "Personal permanente: ocupa una plaza fija de la institución."],
    "022": ["Renglón 022", "Personal por contrato: se contrata por un tiempo definido."],
    "029": ["Renglón 029", "Otras remuneraciones de personal temporal: servicios técnicos o profesionales pagados por honorarios."],
    dietas: ["Dietas", "Pago que reciben los miembros del Concejo Municipal por cada sesión a la que asisten."],
    liquido: ["Líquido", "Monto que la persona recibe después de los descuentos."],
    asignado: ["Presupuesto inicial (asignado)", "Monto aprobado al inicio del año, antes de cualquier modificación."],
    vigente: ["Presupuesto vigente", "Presupuesto inicial más o menos las modificaciones que se aprueban durante el año. Es el monto que se puede gastar."],
    devengado: ["Devengado", "Gasto que ya se reconoce como obligación de pago porque el bien o servicio se recibió. Es la medida usual de ejecución del presupuesto."],
    pagado: ["Pagado", "Dinero que ya salió de la caja municipal."],
    percibido: ["Percibido", "Ingreso que ya entró a la caja municipal."],
    funcionamiento: ["Funcionamiento", "Gasto para operar cada día: salarios, servicios e insumos."],
    inversion: ["Inversión", "Gasto en obras, proyectos y equipo."],
    eemq: ["EEMQ", "Empresa Eléctrica Municipal de Quetzaltenango. Aparece como el programa 45 del presupuesto municipal y mueve una parte grande de los ingresos y gastos."],
    sha256: ["SHA-256", "Huella digital del archivo. Si el PDF cambia en un solo carácter, la huella cambia. Así se detecta si un documento se reemplazó."],
    ocr: ["OCR", "Reconocimiento óptico de caracteres: técnica para leer el texto de un PDF escaneado como imagen."],
  };

  const $ = (id) => document.getElementById(id);

  function esc(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function num(value, digits = 0) {
    return Number(value || 0).toLocaleString("es-GT", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });
  }

  function gtq(value) {
    return "Q " + num(value, 2);
  }

  // Short money format for large figures and chart axes.
  function compact(value) {
    const v = Number(value || 0);
    const abs = Math.abs(v);
    if (abs >= 1e6) return `Q ${num(v / 1e6, 1)} M`;
    if (abs >= 1e3) return `Q ${num(v / 1e3, 0)} mil`;
    return `Q ${num(v, 0)}`;
  }

  // "2026-10" -> "oct 2026". Other formats pass through unchanged.
  function periodLabel(period) {
    const m = /^(\d{4})-(\d{2})$/.exec(String(period || ""));
    return m ? `${MONTHS[Number(m[2]) - 1]} ${m[1]}` : String(period || "-");
  }

  const LAIP = { entityId: DEFAULT_ENTITY, entity: null, entities: [] };

  async function api(path, params = {}) {
    const qs = new URLSearchParams({ entity_id: LAIP.entityId });
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") qs.set(k, String(v));
    });
    const res = await fetch(`/api/${path}?${qs.toString()}`);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  function pageHref(href, hash = "") {
    return `${href}?entidad=${encodeURIComponent(LAIP.entityId)}${hash}`;
  }

  function sourceLink(url, page, label) {
    if (!url) return "—";
    const suffix = page ? `#page=${page}` : "";
    const text = label || (page ? `PDF p.${page}` : "Ver PDF");
    return `<a class="source-link" href="${esc(url)}${suffix}" target="_blank" rel="noopener">${esc(text)}</a>`;
  }

  function term(key, text) {
    const entry = GLOSSARY[key];
    const label = text || (entry ? entry[0].toLowerCase() : key);
    return `<a class="term" data-term="${esc(key)}" href="${pageHref("glosario.html", "#" + key)}">${esc(label)}</a>`;
  }

  function showError(message) {
    const main = document.querySelector("main") || document.body;
    let box = $("pageError");
    if (!box) {
      box = document.createElement("div");
      box.id = "pageError";
      box.className = "wrap";
      main.prepend(box);
    }
    box.innerHTML = `<div class="notice error" role="alert"><strong>No se pudo cargar la información.</strong> ${esc(message)}. Recargue la página o intente más tarde.</div>`;
  }

  function resolveEntity(entities) {
    const ids = new Set(entities.map((e) => e.id));
    const fromUrl = new URLSearchParams(window.location.search).get("entidad");
    let stored = null;
    try {
      stored = window.localStorage.getItem(STORAGE_KEY);
    } catch {
      stored = null;
    }
    const pick = [fromUrl, stored, DEFAULT_ENTITY].find((id) => id && ids.has(id));
    return pick || (entities[0] ? entities[0].id : DEFAULT_ENTITY);
  }

  function selectEntity(id) {
    try {
      window.localStorage.setItem(STORAGE_KEY, id);
    } catch {
      // Storage is optional; the URL carries the selection.
    }
    const url = new URL(window.location.href);
    url.searchParams.set("entidad", id);
    window.location.href = url.toString();
  }

  function renderHeader() {
    const current = document.body.dataset.page || "";
    const header = $("siteHeader");
    if (!header) return;
    const options = LAIP.entities
      .map((e) => `<option value="${esc(e.id)}" ${e.id === LAIP.entityId ? "selected" : ""}>${esc(e.name)}</option>`)
      .join("");
    const links = PAGES.map(
      (p) => `<a href="${pageHref(p.href)}" ${p.id === current ? 'aria-current="page"' : ""}>${p.label}</a>`
    ).join("");
    header.innerHTML = `
      <div class="wrap brand-row">
        <a class="brand" href="${pageHref("index.html")}">
          <svg width="38" height="38" viewBox="0 0 38 38" aria-hidden="true"><rect width="38" height="38" fill="#12586b"/><rect x="8" y="20" width="5" height="10" fill="#f2b134"/><rect x="16.5" y="13" width="5" height="17" fill="#fff"/><rect x="25" y="8" width="5" height="22" fill="#f2b134"/></svg>
          <span>La Información Pública<small>Datos oficiales, ordenados y con su fuente</small></span>
        </a>
        <label class="entity-picker">Municipalidad
          <select id="entitySelect" aria-label="Municipalidad">${options}</select>
        </label>
      </div>
      <nav class="site-nav" aria-label="Secciones"><div class="wrap">
        ${links}
        <span class="nav-spacer"></span>
        <a class="nav-help" href="${pageHref("glosario.html")}" ${current === "glosario" ? 'aria-current="page"' : ""}>Te lo explicamos</a>
      </div></nav>`;
    $("entitySelect").addEventListener("change", (e) => selectEntity(e.target.value));

    document.querySelectorAll("a[data-href]").forEach((a) => {
      const [file, hash] = a.dataset.href.split("#");
      a.href = pageHref(file, hash ? "#" + hash : "");
    });
    document.querySelectorAll("[data-entity-name]").forEach((el) => {
      el.textContent = LAIP.entity ? LAIP.entity.name : "";
    });
    document.querySelectorAll("a[data-portal-link]").forEach((a) => {
      if (LAIP.entity && LAIP.entity.portal_url) a.href = LAIP.entity.portal_url;
    });
    const footer = $("siteFooter");
    if (footer) {
      footer.innerHTML = `<div class="wrap">Los datos provienen de documentos que cada municipalidad publica por obligación del Decreto 57-2008. Este portal muestra hechos y enlaza cada cifra a su PDF oficial; no emite opiniones. <a href="${pageHref("glosario.html", "#metodo")}">Cómo se hizo</a>.</div>`;
    }
  }

  // Glossary popover: shows on hover and on keyboard focus, hides on Escape.
  function bindGlossary() {
    const pop = document.createElement("div");
    pop.className = "popover";
    pop.id = "glossaryPopover";
    pop.setAttribute("role", "tooltip");
    document.body.appendChild(pop);
    const show = (el) => {
      const entry = GLOSSARY[el.dataset.term];
      if (!entry) return;
      pop.innerHTML = `<strong>${esc(entry[0])}</strong>${esc(entry[1])}`;
      pop.style.display = "block";
      el.setAttribute("aria-describedby", pop.id);
      const r = el.getBoundingClientRect();
      const left = Math.max(8, Math.min(window.innerWidth - pop.offsetWidth - 8, r.left));
      const below = r.bottom + 8 + pop.offsetHeight < window.innerHeight;
      pop.style.left = `${left}px`;
      pop.style.top = `${below ? r.bottom + 8 : Math.max(8, r.top - pop.offsetHeight - 8)}px`;
    };
    const hide = () => {
      pop.style.display = "none";
    };
    const target = (e) => (e.target instanceof Element ? e.target.closest("a.term") : null);
    document.addEventListener("mouseover", (e) => target(e) && show(target(e)));
    document.addEventListener("focusin", (e) => target(e) && show(target(e)));
    document.addEventListener("mouseout", (e) => target(e) && hide());
    document.addEventListener("focusout", (e) => target(e) && hide());
    document.addEventListener("keydown", (e) => e.key === "Escape" && hide());
    document.querySelectorAll("a.term[data-term]").forEach((a) => {
      a.href = pageHref("glosario.html", "#" + a.dataset.term);
    });
  }

  // Question tabs: buttons carry data-view, panels use id "view-<name>".
  function showView(name) {
    const btn = document.querySelector(`.qtab[data-view="${CSS.escape(name)}"]`);
    if (!btn) return false;
    document.querySelectorAll(".qtab").forEach((b) => b.setAttribute("aria-selected", String(b === btn)));
    document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + name));
    history.replaceState(null, "", "#" + name);
    return true;
  }

  function bindTabs() {
    const tabs = document.querySelectorAll(".qtab");
    if (tabs.length === 0) return;
    tabs.forEach((b) => b.addEventListener("click", () => showView(b.dataset.view)));
    const initial = window.location.hash.slice(1);
    if (!initial || !showView(initial)) showView(tabs[0].dataset.view);
  }

  // Offset pagination shared by every table. `st` holds offset, limit, total.
  function bindPager(prefix, st, reload) {
    $(prefix + "Prev").addEventListener("click", () => {
      st.offset = Math.max(0, st.offset - st.limit);
      reload();
    });
    $(prefix + "Next").addEventListener("click", () => {
      if (st.offset + st.limit < st.total) {
        st.offset += st.limit;
        reload();
      }
    });
  }

  function renderPager(prefix, st, shown, noun, suffix = "") {
    const start = st.total === 0 ? 0 : st.offset + 1;
    const end = Math.min(st.total, st.offset + shown);
    $(prefix + "Info").textContent = `Se muestran ${num(start)}–${num(end)} de ${num(st.total)} ${noun}${suffix}`;
    $(prefix + "Prev").disabled = st.offset === 0;
    $(prefix + "Next").disabled = st.offset + st.limit >= st.total;
  }

  // Runs a search callback on button click and on Enter in the input.
  function bindSearch(inputId, buttonId, run) {
    $(buttonId).addEventListener("click", run);
    $(inputId).addEventListener("keydown", (e) => e.key === "Enter" && run());
  }

  // Failures in event handlers surface inline, never as a browser alert.
  window.addEventListener("unhandledrejection", (e) => {
    showError(e.reason && e.reason.message ? e.reason.message : String(e.reason));
  });

  function boot(init) {
    document.addEventListener("DOMContentLoaded", async () => {
      try {
        const res = await fetch("/api/entities");
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        LAIP.entities = (await res.json()).items || [];
        LAIP.entityId = resolveEntity(LAIP.entities);
        LAIP.entity = LAIP.entities.find((e) => e.id === LAIP.entityId) || null;
        renderHeader();
        bindGlossary();
        bindTabs();
        if (init) await init();
      } catch (err) {
        console.error(err);
        showError(err.message || String(err));
      }
    });
  }

  Object.assign(LAIP, {
    $, esc, num, gtq, compact, periodLabel, api, pageHref, sourceLink, term, showError,
    showView, bindPager, renderPager, bindSearch, boot, GLOSSARY,
  });
  window.LAIP = LAIP;
})();
