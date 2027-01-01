// Runs before the app on the examples page: its own requests are answered from saved files, and the live app is woken up.
// window.SAVED = { base, live, api: paths to answer (RegExp), french: saved in two languages, post(path, body): file or null, empty: RegExp }
(() => {
  const C = window.SAVED, real = window.fetch.bind(window);
  const fr = () => document.documentElement.lang.startsWith("fr");
  const needsLive = () => fr()
    ? "Cette page ne montre que des exemples enregistrés. Ouvrez l'application en direct, en haut de la page, pour faire cela."
    : "This page only shows saved examples. Open the live app, at the top of the page, to do this.";
  const answer = (body, status) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  const name = (text) => text.replace(/[^\w./-]/g, "_");

  // Saved once, but a deadline passes while the files stay the same.
  const today = new Date().toISOString().slice(0, 10);
  const dated = (x) => { if (x && "deadline_status" in x && x.deadline) x.deadline_status = x.deadline.slice(0, 10) >= today ? "open" : "closed"; };

  window.fetch = async (input, init = {}) => {
    const url = new URL(typeof input === "string" ? input : input.url ?? input, document.baseURI);
    const path = decodeURIComponent(url.pathname.startsWith(C.base) ? url.pathname.slice(C.base.length) : url.pathname.slice(1));
    if (url.origin !== location.origin || !C.api.test(path)) return real(input, init);
    if ((init.method ?? "GET") === "GET" && C.empty?.test(path)) return answer([], 200);
    const q = C.search && url.searchParams.get("q")?.toLowerCase();
    if (C.search) url.searchParams.delete("q");
    const file = (init.method ?? "GET") === "GET" ? path + (url.search ? `~${url.search.slice(1)}` : "") : C.post?.(path, JSON.parse(init.body ?? "{}"));
    const found = file && await real(`${C.base}saved/${name(file)}${C.french && fr() ? ".fr" : ""}.json`);
    if (!found || !found.ok) return answer({ detail: needsLive() }, 503);
    let body = await found.json();
    if (q) body = C.search(path, body, (texts) => texts.some((t) => t?.toLowerCase().includes(q)));
    dated(body);
    body.tenders?.forEach(dated);
    return answer(body, 200);
  };

  // No answer can be read from another address, but it only comes once the app is awake.
  let ready = false;
  const awake = real(C.live, { mode: "no-cors", cache: "no-store" }).then(() => { ready = true; }, () => {});

  document.addEventListener("DOMContentLoaded", () => {
    const bar = document.createElement("aside");
    bar.id = "saved-bar";
    const draw = () => {
      bar.setAttribute("aria-label", fr() ? "Exemples enregistrés" : "Saved examples");
      bar.innerHTML = fr()
        ? `<p><b>Exemples enregistrés</b><span role="status">${ready ? "L'application en direct est prête." : "L'application en direct démarre, jusqu'à une minute."}</span></p><a href="${C.live}">Ouvrir en direct</a>`
        : `<p><b>Saved examples</b><span role="status">${ready ? "The live app is ready." : "The live app is starting, up to a minute."}</span></p><a href="${C.live}">Open the live app</a>`;
    };
    draw();
    document.body.prepend(bar);
    awake.then(draw);
    new MutationObserver(draw).observe(document.documentElement, { attributeFilter: ["lang"] });
  });
})();
