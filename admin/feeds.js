(() => {
  "use strict";
  const byId = id => document.getElementById(id);
  const dialog = byId("editor");
  const form = byId("feedForm");
  let districts = {}, districtStats = {};
  let publishers = new Set(), editions = new Set();
  const protectedFeed = id => !!districts[id] || publishers.has(id) || editions.has(id);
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
    for (const id of Object.keys(districts)) {
      stats.delete(id);
      if (districtStats[id]) stats.set(id, districtStats[id]);
    }
    const failed = [...stats.values()].filter(f => f.error).length;
    byId("feedCount").textContent = enabled.length + " of " + feeds.length + " enabled · " +
      enabled.filter(f => f.livewire).length + " on Live Wire · " + enabled.filter(f=>districts[f.id]).length + " districts · " +
      enabled.filter(f => publishers.has(f.id)).length + " Samayam · " +
      enabled.filter(f => editions.has(f.id)).length + " regional listings" +
      (failed ? " · " + failed + " failed last run" : "");
    byId("manage").disabled = false;
    byId("collectDistricts").hidden = !editable;
    if (editable) updateTargets(enabled);
    else byId("districtPanel").hidden = true;
    byId("collectNow").hidden = !editable;
    byId("manage").textContent = byId("manager").hidden ? (editable ? "Manage feeds" : "View feeds") : "Close list";
    byId("addFeed").hidden = !editable;
    byId("access").innerHTML = editable
      ? "Local editing · Changes apply to the next collection on this checkout."
      : 'Read only · Use the local editor or <a href="https://github.com/sak-world/iNEWS/blob/main/collector/feed-directory.json" target="_blank" rel="noopener">review feeds on GitHub ↗</a>.';
    byId("feedList").innerHTML = feeds.map((f, i) => {
      const result = stats.get(f.id);
      let status = '<span class="muted">No run yet</span>';
      if (result?.error) {
        const message = result.error === "HTTP 429" ? "Rate limited (HTTP 429)" : result.error;
        status = '<span class="danger">' + esc(message) + '</span>' +
          (result.reused ? '<small>Reusing ' + result.reused + ' recent stories</small>' : '');
      }
      else if (result && !result.count) status = "No recent stories";
      else if (result) status = '<b>' + result.count + (districts[f.id] ? ' stored stories' : ' stories') + '</b><small>Newest ' + fmtTime(result.newest) + ' IST</small>';
      if (Number.isInteger(result?.visibleSummaries)) {
        const visible = result.visibleCount ?? Math.min(50, result.count - result.suppressed);
        status += visible ? '<small>' + result.visibleSummaries + ' of ' + visible +
          ' visible with summaries · ' + Math.round(100 * result.visibleSummaries / visible) + '% coverage</small>'
          : '<small>No visible stories</small>';
      } else if (Number.isInteger(result?.summaries)) status += '<small>' + result.summaries + ' with summaries</small>';
      if (Number.isInteger(result?.suppressed)) status += '<small>' + result.suppressed + ' suppressed</small>';
      if (Number.isInteger(result?.queued) && result.queued > 0)
        status += '<small>' + result.queued + ' awaiting summary lookup or retry</small>';
      if (result?.checked) status += '<small>Checked ' + fmtTime(result.checked) + ' IST</small>';
      if (publishers.has(f.id) || editions.has(f.id)) status = "District workflow";
      const domain = new URL(f.url).hostname;
      return '<div class="feed-row"><div><strong>' + esc(f.name) + '</strong>' +
        '<small>' + (editions.has(f.id) ? "Regional listing" : publishers.has(f.id) ? "District supplement" : districts[f.id] ? "District RSS" : f.type === "website" ? "Website" : "RSS") + ' · <a href="' + articleLink(f.url) + '" target="_blank" rel="noopener noreferrer">' + esc(domain) + ' ↗</a></small></div>' +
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
      const result = await fetch("../collector/feed-directory.json", {cache: "no-cache"});
      if (!result.ok) throw new Error("Configuration unavailable");
      const config = await result.json();
      const catalog = await fetch("../collector/districts.json", {cache:"no-cache"})
        .then(r => r.ok ? r.json() : null).catch(() => null);
      districts = catalog || {};
      districtStats = await fetch("district-status.json", {cache:"no-cache"}).then(r=>r.json()).catch(()=>({}));
      if (dialog.open || saving) return;
      editable = !!catalog && location.hostname === "127.0.0.1" && result.headers.get("X-iNEWS-Editor") === "local";
      editions = new Set(config.filter(r => r.route === "regional").map(r => r.configured));
      publishers = new Set(config.filter(r => r.route === "samayam").map(r => r.configured));
      feeds = config.filter(r => r.configured).map(r => ({
        id:r.configured, name:r.name, url:r.url, enabled:r.enabled, livewire:r.livewire,
        ...(r.type ? {type:r.type} : {})
      }));
      renderFeeds();
      if (!catalog) {
        byId("feedCount").textContent = feeds.length + " sources · District configuration unavailable. Read only until the next successful refresh.";
      }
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

  const target = byId("districtTarget");
  let collecting = false;
  function updateTargets(enabled) {
    const prior = target.value;
    const ids = enabled.map(f => f.id).filter(id => districts[id]);
    const failed = ids.filter(id => districtStats[id]?.error);
    target.replaceChildren(new Option("Select a group or district…", ""));
    const add = (parent, label, value, disabled) => {
      const option = new Option(label, value);
      option.disabled = disabled;
      parent.appendChild(option);
    };
    const group = label => {
      const el = document.createElement("optgroup");
      el.label = label;
      target.appendChild(el);
      return el;
    };
    const directions = group("By direction");
    const labels = {north:"North · வடக்கு", south:"South · தெற்கு", west:"West · மேற்கு",
                    east:"East · கிழக்கு", central:"Central · மத்திய"};
    for (const [id, label] of Object.entries(labels)) {
      const count = ids.filter(key => districts[key].direction === id).length;
      add(directions, label + " (" + count + ")", id, !count);
    }
    const other = group("Other options");
    add(other, "Retry failed feeds only (" + failed.length + ")", "failed", !failed.length);
    add(other, "All enabled districts (" + ids.length + ")", "all", !ids.length);
    const single = group("Individual district");
    for (const id of ids) add(single, districts[id].name + " · " + id, id, false);
    if ([...target.options].some(o => o.value === prior && !o.disabled)) target.value = prior;
    byId("runDistricts").disabled = collecting || !target.value;
  }
  target.onchange = () => { byId("runDistricts").disabled = collecting || !target.value; };
  byId("collectDistricts").onclick = () => {
    const panel = byId("districtPanel");
    panel.hidden = !panel.hidden;
    byId("collectDistricts").setAttribute("aria-expanded", String(!panel.hidden));
    if (!panel.hidden) target.focus();
  };
  function elapsedTime(start) {
    const seconds = Math.round((performance.now() - start) / 1000);
    if (seconds === 0) return "<1s";
    if (seconds < 60) return seconds + "s";
    return Math.floor(seconds / 60) + "m " + (seconds % 60) + "s";
  }

  byId("districtPanel").onsubmit = async event => {
    event.preventDefault();
    if (!editable || !target.value || collecting) return;
    const choice = target.value;
    const label = target.selectedOptions[0].text;
    const status = byId("collectionStatus");
    collecting = true;
    target.disabled = byId("runDistricts").disabled = byId("collectNow").disabled = true;
    status.hidden = false;
    status.className = "note";
    status.textContent = "Collecting " + label + "…";
    const started = performance.now();
    try {
      const result = await post("district-batch", {target: choice});
      const skipped = result.total - result.updated - result.failed;
      status.textContent = label + " · " + result.updated + " successful · " + result.failed +
        " failed · " + skipped + " skipped (" + result.recent + " recent) · " +
        (result.updated ? result.suppressed + " suppressed · " : "") + elapsedTime(started) + " elapsed." +
        (result.retry_until ? " Rate limited until " + fmtTime(result.retry_until) + " IST." : "");
      await refresh();
    } catch (error) {
      status.className = "danger";
      status.textContent = error.message + " · " + elapsedTime(started) + " elapsed.";
    } finally {
      collecting = false;
      target.disabled = byId("collectNow").disabled = false;
      byId("runDistricts").disabled = !target.value;
    }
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
    byId("editorTitle").textContent = feed ? "Edit source" : "Add source";
    byId("feedName").value = feed?.name || "";
    byId("feedId").value = feed?.id || "";
    byId("feedId").readOnly = !!feed;
    byId("feedType").value = feed?.type || "rss";
    updateType();
    byId("feedUrl").value = feed?.url || "";
    byId("feedUrl").readOnly = editions.has(feed?.id);
    byId("feedEnabled").checked = feed?.enabled ?? true;
    byId("feedType").disabled = byId("feedWire").disabled = protectedFeed(feed?.id);
    byId("feedWire").checked = feed?.livewire ?? false;
    byId("deleteFeed").hidden = !feed || protectedFeed(feed.id);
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
  function updateType() {
    const website = byId("feedType").value === "website";
    byId("websiteHint").hidden = !website;
    byId("urlLabel").textContent = website ? "Listing URL" : "RSS URL";
    byId("feedUrl").placeholder = website ? "https://example.org/news/" : "https://example.org/feed.xml";
    byId("testFeed").textContent = website ? "Test website" : "Test feed";
    byId("testResult").textContent = "";
    byId("formError").textContent = "";
  }
  byId("feedType").onchange = updateType;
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
      byId("feedType").disabled = byId("feedWire").disabled = protectedFeed(feeds[editing]?.id);
    }
  }

  byId("testFeed").onclick = async () => {
    if (!byId("feedUrl").reportValidity()) return;
    byId("testResult").textContent = "Checking source…";
    const stats = await request("test", {edition: editions.has(feeds[editing]?.id) ? feeds[editing].id : undefined, type: byId("feedType").value, url: byId("feedUrl").value.trim()});
    byId("testResult").textContent = stats
      ? stats.count + " stories · Newest " + fmtTime(stats.newest) + " IST" + (stats.sample ? " · " + stats.sample : "") : "";
  };

  async function save(next) {
    byId("testResult").textContent = "Validating changes…";
    const result = await request("save", {original: feeds, feeds: next});
    byId("testResult").textContent = "";
    if (!result) return;
    feeds = result;
    window.dispatchEvent(new Event("registrySaved"));
    dialog.close();
    renderFeeds();
    byId("collectionStatus").hidden = true;
    byId("saved").textContent = "Saved locally in collector/feed-directory.json. Changes apply on the next relevant collection.";
    byId("saved").hidden = false;
  }

  form.onsubmit = event => {
    event.preventDefault();
    const next = feeds.slice();
    next[editing < 0 ? next.length : editing] = {
      ...(byId("feedType").value === "website" ? {type: "website"} : {}),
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
