// Glossary page: renders every definition from the shared glossary.
(function () {
  const { $, esc, boot, GLOSSARY } = window.LAIP;

  boot(() => {
    const entries = Object.entries(GLOSSARY).sort((a, b) => a[1][0].localeCompare(b[1][0], "es"));
    $("glossaryList").innerHTML = entries
      .map(([key, [name, text]]) => `<dt id="${esc(key)}">${esc(name)}</dt><dd>${esc(text)}</dd>`)
      .join("");
    // The list renders after load, so the browser needs a second pass to reach the anchor.
    const target = window.location.hash ? document.getElementById(window.location.hash.slice(1)) : null;
    if (target) target.scrollIntoView({ block: "start" });
  });
})();
