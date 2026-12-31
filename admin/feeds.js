(() => {
  "use strict";
  const byId = id => document.getElementById(id);
  const dialog = byId("editor");
  const form = byId("feedForm");
  let feeds = [], editable = false, editing = -1;
  let snapshot, newest, refreshing = false, saving = false;

  function relativeTime(seconds) {
    const minutes = Math.floor((Date.now() / 1000 - seconds) / 60);
    if (minutes < 0) return "Future timestamp";
    if (minutes < 1) return "Just now";
    if (minutes < 60) return minutes + " min ago";
    if (minutes < 1440) return Math.floor(minutes / 60) + " h " + minutes % 60 + " min ago";
    return Math.floor(minutes / 1440) + " days ago";
  }

  function showTime(id, ageId, seconds) {
    byId(id).textContent = seconds ? fmtTime(seconds) + " IST" : "Unavailable";
    byId(ageId).textContent = seconds ? relativeTime(seconds) : "";
    byId(ageId).classList.toggle("late", !!seconds && Date.now() / 1000 - seconds > 1800);
  }

  function renderFeeds() {
    const enabled = feeds.filter(f => f.enabled);
    const stats = new Map((snapshot?.feeds || []).map(f => [f.id, f]));
    const failed = [...stats.values()].filter(f => f.error).length;
    byId("feedCount").textContent = enabled.length + " of " + feeds.length + " enabled · " +
      enabled.filter(f => f.livewire).length + " on Live Wire" +
      (failed ? " · " + failed + " failed last run" : "");
    byId("manage").disabled = false;
    byId("collectNow").hidden = !editable;
    byId("manage").textContent = byId("manager").hidden ? (editable ? "Manage feeds" : "View feeds") : "Close list";
    byId("addFeed").hidden = !editable;
    byId("access").innerHTML = editable
      ? "Local editing · Changes apply to the next collection on this checkout."
      : 'Read only · Use the local editor or <a href="https://github.com/sak-world/iNEWS/blob/main/collector/feeds.json" target="_blank" rel="noopener">review feeds on GitHub ↗</a>.';
    byId("feedList").innerHTML = feeds.map((f, i) => {
      const result = stats.get(f.id);
      let status = '<span class="muted">No run yet</span>';
      if (result?.error) {
        const message = result.error === "HTTP 429" ? "Rate limited (HTTP 429)" : result.error;
        status = '<span class="danger">' + esc(message) + '</span>' +
          (result.reused ? '<small>Reusing ' + result.reused + ' recent stories</small>' : '');
      }
      else if (result) status = '<b>' + result.count + ' stories</b><small>Newest ' + fmtTime(result.newest) + ' IST</small>';
      const domain = new URL(f.url).hostname;
      return '<div class="feed-row"><div><strong>' + esc(f.name) + '</strong>' +
        '<small><a href="' + articleLink(f.url) + '" target="_blank" rel="noopener noreferrer">' + esc(domain) + ' ↗</a></small></div>' +
        '<div><span class="age ' + (f.enabled ? 'a1">Enabled' : '">Disabled') + '</span>' +
        (f.livewire && f.enabled ? ' <span class="age a2">Live Wire</span>' : '') + '</div>' +
        '<div><small>Last run</small>' + status + '</div>' +
        (editable ? '<button class="btn" data-index="' + i + '" aria-label="Edit ' + esc(f.name) + '">Edit</button>' : '') + '</div>';
    }).join("");
  }

  async function refresh() {
    if (refreshing || document.hidden) return;
    refreshing = true;
    try {
      const result = await fetch("snapshot.json", {cache: "no-cache"});
      if (!result.ok) throw new Error("Snapshot unavailable");
      const data = await result.json();
      if (!snapshot || data.collected !== snapshot.collected) {
        showSnapshot(data);
        snapshot = data;
      }
      byId("snapshotWarning").hidden = true;
    } catch {
      byId("snapshotWarning").hidden = false;
      byId("snapshotWarning").textContent = snapshot
        ? "Refresh failed. Showing the last available collection."
        : "No snapshot available. Run the collector to populate this view.";
    }
    showTime("collected", "runAge", snapshot?.collected);
    try {
      const result = await fetch("../tn-ta/livewire.json", {cache: "no-cache"});
      if (!result.ok) throw new Error("Live Wire unavailable");
      newest = showPublished(await result.json());
    } catch {
      byId("publishedStats").textContent = "Could not load the published Live Wire.";
    }
    showTime("newest", "storyAge", newest);
    try {
      if (dialog.open || saving) return;
      const result = await fetch("../collector/feeds.json", {cache: "no-cache"});
      if (!result.ok) throw new Error("Configuration unavailable");
      const config = await result.json();
      if (dialog.open || saving) return;
      editable = location.hostname === "127.0.0.1" && result.headers.get("X-iNEWS-Editor") === "local";
      feeds = config;
      renderFeeds();
    } catch {
      byId("feedCount").textContent = "Could not load the feed configuration. Retrying in one minute.";
      byId("manage").disabled = true;
      byId("manager").hidden = true;
      byId("manage").setAttribute("aria-expanded", "false");
    } finally {
      refreshing = false;
    }
  }

  byId("manage").onclick = () => {
    const panel = byId("manager");
    panel.hidden = !panel.hidden;
    byId("manage").setAttribute("aria-expanded", String(!panel.hidden));
    renderFeeds();
  };

  byId("collectNow").onclick = async () => {
    const button = byId("collectNow");
    const status = byId("collectionStatus");
    button.disabled = true;
    status.hidden = false;
    byId("saved").hidden = true;
    status.className = "note";
    status.textContent = "Collecting news from enabled feeds…";
    try {
      const result = await post("collect", {});
      status.textContent = "Collected " + result.stories + " unique stories. " +
        (result.candidates ? result.candidates + " Live Wire candidates." : "No Live Wire candidates.");
      await refresh();
    } catch (error) {
      status.className = "danger";
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  };

  function edit(index) {
    if (!editable) return;
    editing = index;
    const feed = feeds[index];
    byId("editorTitle").textContent = feed ? "Edit RSS feed" : "Add RSS feed";
    byId("feedName").value = feed?.name || "";
    byId("feedId").value = feed?.id || "";
    byId("feedId").readOnly = !!feed;
    byId("feedUrl").value = feed?.url || "";
    byId("feedEnabled").checked = feed?.enabled ?? true;
    byId("feedWire").checked = feed?.livewire ?? false;
    byId("deleteFeed").hidden = !feed;
    byId("testResult").textContent = "";
    byId("formError").textContent = "";
    byId("saved").hidden = true;
    dialog.showModal();
  }

  byId("addFeed").onclick = () => edit(-1);
  byId("feedList").onclick = event => {
    const button = event.target.closest("button[data-index]");
    if (button) edit(Number(button.dataset.index));
  };
  byId("cancelFeed").onclick = () => dialog.close();
  byId("feedUrl").oninput = () => { byId("testResult").textContent = ""; };
  dialog.oncancel = event => { if (saving) event.preventDefault(); };

  async function post(action, data) {
    const response = await fetch("api/" + action, {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Request failed.");
    return result;
  }

  async function request(action, data) {
    saving = true;
    byId("formError").textContent = "";
    for (const input of form.elements) input.disabled = true;
    try {
      return await post(action, data);
    } catch (error) {
      byId("formError").textContent = error.message;
    } finally {
      saving = false;
      for (const input of form.elements) input.disabled = false;
    }
  }

  byId("testFeed").onclick = async () => {
    if (!byId("feedUrl").reportValidity()) return;
    byId("testResult").textContent = "Checking RSS…";
    const stats = await request("test", {url: byId("feedUrl").value.trim()});
    byId("testResult").textContent = stats
      ? stats.count + " stories · Newest " + fmtTime(stats.newest) + " IST" : "";
  };

  async function save(next) {
    byId("testResult").textContent = "Validating changes…";
    const result = await request("save", {original: feeds, feeds: next});
    byId("testResult").textContent = "";
    if (!result) return;
    feeds = result;
    dialog.close();
    renderFeeds();
    byId("collectionStatus").hidden = true;
    byId("saved").textContent = "Saved locally in collector/feeds.json. Select Collect now to refresh the stories.";
    byId("saved").hidden = false;
  }

  form.onsubmit = event => {
    event.preventDefault();
    const next = feeds.slice();
    next[editing < 0 ? next.length : editing] = {
      id: byId("feedId").value.trim(),
      name: byId("feedName").value.trim(),
      url: byId("feedUrl").value.trim(),
      enabled: byId("feedEnabled").checked,
      livewire: byId("feedWire").checked
    };
    save(next);
  };
  byId("deleteFeed").onclick = () => {
    if (editing >= 0 && confirm("Remove “" + feeds[editing].name + "” from this checkout?")) {
      save(feeds.filter((_, i) => i !== editing));
    }
  };

  refresh();
  setInterval(refresh, 60000);
  document.addEventListener("visibilitychange", refresh);
})();
