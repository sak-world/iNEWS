(() => {
  const el = id => document.getElementById(id);
  const panel = el("directory");
  const group = el("directoryGroup"), status = el("directoryStatus");
  const filter = el("directoryFilter"), query = el("directoryQuery");
  const size = 10;
  let rows = [], page = 0, loaded = false;

  function add(parent, tag, text) {
    const child = document.createElement(tag);
    child.textContent = text;
    parent.append(child);
    return child;
  }
  function date(seconds) {
    return new Date(seconds * 1000).toLocaleString("en-GB", {
      dateStyle:"medium", timeStyle:"short", timeZone:"Asia/Kolkata"
    }) + " IST";
  }
  function rate(count, total) {
    return total ? Math.round(100 * count / total) + "%" : "—";
  }
  function draw() {
    const search = query.value.trim().toLowerCase();
    const list = rows.filter(r =>
      (!group.value || r.category === group.value) &&
      (!status.value || r.status === status.value) &&
      (!filter.value || (filter.value === "ta" ? r.language === "ta" : r[filter.value])) &&
      [r.id,r.name,r.publisher,r.district,r.configured,r.url].join(" ").toLowerCase().includes(search)
    );
    const start = page * size;
    el("directoryCount").textContent = list.length
      ? (start + 1) + "–" + Math.min(start + size, list.length) + " of " + list.length : "No matches";
    el("directoryPrev").disabled = page === 0;
    el("directoryNext").disabled = start + size >= list.length;
    const container = el("directoryRows");
    container.replaceChildren();
    for (const r of list.slice(start, start + size)) {
      const row = add(container, "article", "");
      const source = add(row, "div", "");
      const link = add(source, "a", r.name);
      if (r.url.startsWith("https://")) link.href = r.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      add(source, "small", [r.id, r.category, r.language === "und" ? "" : r.language.toUpperCase(),
        r.district, r.repaired && "Repaired URL", r.configured && (r.enabled ? "Enabled · " : "Disabled · ") + r.configured].filter(Boolean).join(" · "));
      add(source, "small", r.publisher);
      const health = add(row, "div", "");
      add(health, "strong", r.status).dataset.status = r.status;
      if (r.checked) add(health, "small", r.ms + " ms · " + date(r.checked));
      if (r.reason) add(health, "small", r.reason);
      if (r.latest && r.route === "regional") {
        add(health, "small", "Newest · " + date(r.latest));
        const metrics = add(row, "div", "");
        add(metrics, "strong", r.matched + " district matches");
        add(metrics, "small", r.fresh + " fresh of " + r.items + " · " + r.accepted + " accepted summaries");
      } else if (r.latest) {
        add(health, "small", "Newest · " + date(r.latest));
        const metrics = add(row, "div", "");
        add(metrics, "strong", r.new + " new matches");
        add(metrics, "small", r.fresh + " fresh of " + r.items + " · " + r.matched + " district matches");
        add(metrics, "small", r.summaries + " summaries (" + rate(r.summaries,r.fresh) + ") · " +
          rate(r.duplicates,r.fresh) + " duplicates");
      }
    }
  }
  function options(select, field) {
    const saved = select.value;
    select.length = 1;
    for (const value of [...new Set(rows.map(r => r[field]))].sort()) select.add(new Option(value, value));
    select.value = saved;
    if (select.selectedIndex < 0) select.selectedIndex = 0;
  }
  function editions(report) {
    el("editionImpact").hidden = !report?.publishers;
    if (!report?.publishers) return;
    const districts = Object.values(report.districts);
    const sum = field => districts.reduce((total,r) => total + r[field],0);
    el("editionTime").textContent = date(report.generated) + " · " + districts.length +
      " districts · Visible summaries " + sum("before") + " → " + sum("after") +
      " of " + sum("visible") + " stories after collection";
    const list = el("editionRows");
    list.replaceChildren();
    for (const [publisher, data] of Object.entries(report.publishers).sort((a,b) => b[1].unique - a[1].unique)) {
      const btn = add(list, "button", "");
      btn.type = "button";
      add(btn, "strong", publisher);
      add(btn, "span", data.read + "/" + data.pages + " pages read");
      add(btn, "span", data.fresh + " fresh · " + data.accepted + " accepted");
      add(btn, "span", data.matched + " district matches");
      add(btn, "b", data.unique + " unique summaries");
      btn.onclick = () => {
        query.value = publisher;
        group.value = "Regional editions";
        filter.value = status.value = "";
        page = 0;
        draw();
        query.focus();
      };
    }
  }
  async function load() {
    loaded = true;
    el("reloadDirectory").disabled = true;
    try {
      const response = await fetch("../collector/feed-directory.json", {cache:"no-store"});
      if (!response.ok) throw Error();
      const inventory = await response.json();
      const report = await fetch("feed-health.json", {cache:"no-store"})
        .then(r => r.ok ? r.json() : null).catch(() => null);
      const regional = await fetch("regional-health.json", {cache:"no-store"})
        .then(r => r.ok ? r.json() : null).catch(() => null);
      editions(regional);
      rows = inventory.map(r => ({...r, status:r.kind === "reference" ? "Reference" : "Untested",
        ...report?.results?.[r.id], ...regional?.results?.[r.id], ...(r.configured && !r.enabled ? {status:"Disabled"} : {})}));
      rows.sort((a,b) => (b.new || 0) - (a.new || 0) || (b.fresh || 0) - (a.fresh || 0) ||
        Number(!!b.checked) - Number(!!a.checked));
      el("directoryTime").textContent = report ? "Read-only sample · " + date(report.generated) :
        regional ? "Regional sample · " + date(regional.generated) : "Inventory only · No local health report available";
      const stats = el("directoryStats");
      stats.replaceChildren();
      for (const [label, test] of [["Configured sources",r => r.configured],
        ["Reference sites",r => r.kind === "reference"],["Checked",r => r.checked],["Fresh",r => r.fresh]]) {
        const box = add(stats,"div","");
        box.className = "stat";
        add(box,"b",rows.filter(test).length);
        add(box,"span",label);
      }
      options(group,"category");
      options(status,"status");
      page = 0;
      draw();
    } catch {
      el("directoryTime").textContent = "Directory unavailable. Reload to retry.";
    } finally {
      el("reloadDirectory").disabled = false;
    }
  }
  for (const input of [group,status,filter,query]) input.oninput = () => { page = 0; draw(); };
  el("directoryPrev").onclick = () => { page--; draw(); };
  el("directoryNext").onclick = () => { page++; draw(); };
  window.addEventListener("registrySaved", () => {
    loaded = false;
    if (panel.open) load();
  });
  el("reloadDirectory").onclick = load;
  panel.ontoggle = () => { if (panel.open && !loaded) load(); };
  if (location.hash === "#directory") panel.open = true;
})();
