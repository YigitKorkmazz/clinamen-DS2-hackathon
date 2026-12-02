// clinamen — chat UI. Conversations are kept in localStorage on this device;
// the server keeps the model's context per session_id.
(() => {
  const STORE = "clinamen.chats.v1";
  const SERIES = ["#1e5f66", "#b5601c", "#6d5ba8", "#c0507a", "#3f78b5", "#6b8e3a", "#2c9aa8", "#a27a12"];
  const LIMIT = "#a33a2a";
  const $ = (id) => document.getElementById(id);
  const app = $("app");

  let chats = load();
  let activeId = null;
  let selected = null; // index of the turn whose evidence is shown
  let busy = false;

  // ---- storage --------------------------------------------------------------
  function load() {
    try { return JSON.parse(localStorage.getItem(STORE)) || []; } catch { return []; }
  }
  function save() {
    try { localStorage.setItem(STORE, JSON.stringify(chats.slice(0, 50))); } catch { /* storage full: keep in memory */ }
  }
  const active = () => chats.find((c) => c.id === activeId) || null;

  // ---- helpers --------------------------------------------------------------
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const icon = {
    swerve: '<svg viewBox="0 0 32 24" aria-hidden="true" class="swerve"><path d="M2 20 C 12 20, 14 5, 27 5"/><circle cx="27" cy="5" r="3"/></svg>',
    trash: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M5 6h10M8 6V4h4v2M6.5 6l.7 10h5.6l.7-10"/></svg>',
    layers: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 3l7 4-7 4-7-4 7-4zM3 11l7 4 7-4"/></svg>',
    alert: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 3l8 14H2L10 3zM10 8v4M10 14.5v.5"/></svg>',
  };

  function renderText(text) {
    const out = []; let list = [];
    const flush = () => { if (list.length) { out.push("<ul>" + list.join("") + "</ul>"); list = []; } };
    for (const raw of String(text).split("\n")) {
      const line = esc(raw).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
      if (/^\s*[-*•]\s+/.test(raw)) { list.push("<li>" + line.replace(/^\s*[-*•]\s+/, "") + "</li>"); continue; }
      flush();
      if (line.trim()) out.push("<p>" + line + "</p>");
    }
    flush();
    return out.join("");
  }
  const fmtTime = (iso) => (iso ? new Date(iso).toISOString().replace("T", " ").slice(0, 16) + " UTC" : "");

  // ---- sidebar ----------------------------------------------------------------
  function renderHistory() {
    const sorted = [...chats].sort((a, b) => b.updatedAt - a.updatedAt);
    $("history").innerHTML = sorted.map((c) => `
      <li>
        <button class="history-item" type="button" data-id="${esc(c.id)}" aria-current="${c.id === activeId}">${esc(c.title)}</button>
        <button class="history-delete" type="button" data-delete="${esc(c.id)}" aria-label="Delete “${esc(c.title)}”">${icon.trash}</button>
      </li>`).join("");
    $("historyEmpty").hidden = sorted.length > 0;
  }

  // ---- conversation -------------------------------------------------------------
  function renderChat() {
    const chat = active();
    const turns = chat ? chat.turns : [];
    $("welcome").hidden = turns.length > 0;
    $("chatTitle").textContent = chat ? chat.title : "New conversation";
    $("messages").innerHTML = turns.map((t, i) => {
      const user = `<li class="msg user">${esc(t.q)}</li>`;
      let body;
      if (t.pending) body = `<div class="typing" aria-label="Thinking"><span></span><span></span><span></span></div>`;
      else if (t.error) body = `<p>${esc(t.error)}</p>`;
      else body = renderText(t.a);
      const ev = t.evidence;
      // Data notes are written by the code that fetched the data, not by the model.
      const notes = ev && !t.pending && ev.warnings.length
        ? `<ul class="answer-notes" aria-label="Data notes">${ev.warnings.map((w) => `<li>${icon.alert}<span>${esc(w)}</span></li>`).join("")}</ul>` : "";
      const tools = ev && !t.pending ? `
        <div class="answer-tools">
          <button class="chip" type="button" data-turn="${i}" aria-pressed="${i === selected}">${icon.layers}Sources · ${ev.sources.length}</button>
          ${t.fallback ? `<span class="chip warn-chip">Computed facts shown</span>` : ""}
        </div>` : "";
      return user + `<li class="msg agent${t.error ? " error" : ""}"><div class="avatar" aria-hidden="true">${icon.swerve}</div><div class="answer">${body}${notes}${tools}</div></li>`;
    }).join("");
    const scroller = $("scroller");
    scroller.scrollTop = turns.length ? scroller.scrollHeight : 0;
  }

  function render() { renderHistory(); renderChat(); renderEvidence(); }

  // ---- evidence -------------------------------------------------------------------
  const EMPTY_EVIDENCE = $("evidence").innerHTML;

  function chartSVG(chart) {
    const W = 380, H = 200, L = 34, R = 8, T = 10, B = 26;
    const labels = [...new Set(chart.series.flatMap((s) => s.points.map((p) => p[0])))].sort();
    const values = chart.series.flatMap((s) => s.points.map((p) => p[1])).filter((v) => v !== null);
    if (!labels.length || !values.length) return "<p class='fine'>No values to plot.</p>";
    const maxV = Math.max(...values, chart.limit_value || 0) * 1.12;
    const x = (i) => L + (labels.length === 1 ? (W - L - R) / 2 : (i * (W - L - R)) / (labels.length - 1));
    const y = (v) => T + (H - T - B) * (1 - v / maxV);
    let svg = `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${esc(chart.title)} for ${chart.series.length} sensor(s)">`;
    for (let k = 0; k <= 4; k++) {
      const v = (maxV * k) / 4;
      svg += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="#eee7dc"/><text x="${L - 6}" y="${y(v) + 3.5}" font-size="10" text-anchor="end" fill="#6b6258">${Math.round(v)}</text>`;
    }
    const step = Math.max(1, Math.ceil(labels.length / 6));
    labels.forEach((lab, i) => {
      if (i % step === 0) {
        const t = chart.granularity === "hour" ? lab.slice(5, 13).replace("T", " ") + "h" : lab.slice(5);
        svg += `<text x="${x(i)}" y="${H - 7}" font-size="10" text-anchor="middle" fill="#6b6258">${esc(t)}</text>`;
      }
    });
    if (chart.limit_value) {
      svg += `<line x1="${L}" x2="${W - R}" y1="${y(chart.limit_value)}" y2="${y(chart.limit_value)}" stroke="${LIMIT}" stroke-width="1.4" stroke-dasharray="5 4"/>`;
    }
    chart.series.forEach((s, si) => {
      const color = SERIES[si % SERIES.length];
      const idx = new Map(s.points.map((p) => [p[0], p[1]]));
      let d = "", pen = false, dots = "";
      labels.forEach((lab, i) => {
        const v = idx.get(lab);
        if (v === undefined || v === null) { pen = false; return; }
        d += (pen ? "L" : "M") + x(i).toFixed(1) + " " + y(v).toFixed(1) + " "; pen = true;
        if (chart.granularity === "day") dots += `<circle cx="${x(i).toFixed(1)}" cy="${y(v).toFixed(1)}" r="2.6" fill="${color}"><title>${esc(s.name)} · ${esc(lab)}: ${v} ${esc(chart.unit)}</title></circle>`;
      });
      svg += `<path d="${d}" fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>${dots}`;
    });
    svg += "</svg>";
    const legend = chart.series.map((s, si) => `<span><i style="--c:${SERIES[si % SERIES.length]}"></i>${esc(s.name)}</span>`).join("")
      + (chart.limit_value ? `<span><i class="dash" style="--c:${LIMIT}"></i>${esc(chart.limit_label)}</span>` : "");
    return svg + `<div class="legend">${legend}</div>`;
  }

  function renderEvidence() {
    const chat = active();
    const turn = chat && selected !== null ? chat.turns[selected] : null;
    const ev = turn && turn.evidence;
    if (!ev) { $("evidence").innerHTML = EMPTY_EVIDENCE; return; }
    const ORIGIN = { api: "Connector API", cache: "Cached API call", sample: "Sample data" };
    const parts = [];
    if (ev.warnings.length) parts.push(`<div class="ev-block">${ev.warnings.map((w) => `<div class="note">${icon.alert}<span>${esc(w)}</span></div>`).join("")}</div>`);
    ev.charts.forEach((c) => parts.push(`<div class="ev-block"><h3>${esc(c.title)} <small>${esc(c.unit)}</small></h3><div class="chart-card">${chartSVG(c)}</div></div>`));
    if (ev.key_facts && ev.key_facts.length) parts.push(`<div class="ev-block"><h3>Computed facts</h3><ul class="facts">${ev.key_facts.map((f) => `<li>${esc(f)}</li>`).join("")}</ul></div>`);
    if (ev.periods.length) parts.push(`<div class="ev-block"><h3>Period</h3>${ev.periods.map((p) => `<div class="period">${esc(p.start)} → ${esc(p.end)}</div>`).join("")}</div>`);
    if (ev.sensors.length) parts.push(`<div class="ev-block"><h3>Sensors</h3><table class="ev-table"><tr><th>ID</th><th>Name</th><th>Area</th></tr>${
      ev.sensors.map((s) => `<tr><td>${esc(s.id)}</td><td>${esc(s.name)}</td><td>${esc(s.area)}</td></tr>`).join("")}</table></div>`);
    if (ev.sources.length) parts.push(`<div class="ev-block"><h3>Data sources</h3><table class="ev-table"><tr><th>Dataset</th><th>Origin</th><th>Records</th></tr>${
      ev.sources.map((s) => `<tr>
        <td>${esc(s.catalog_id)}<br><code>${esc(s.endpoint)}</code>${Object.keys(s.params).length ? `<br><code>${esc(JSON.stringify(s.params))}</code>` : ""}<br><code>fetched ${esc(fmtTime(s.fetched_at))}</code></td>
        <td><span class="origin ${esc(s.origin)}">${ORIGIN[s.origin] || esc(s.origin)}</span></td>
        <td>${esc(s.records)}${s.total_available != null ? " of " + esc(s.total_available) : ""}${s.truncated ? "<br><strong>partial</strong>" : ""}</td></tr>`).join("")}</table></div>`);
    if (ev.answer_checks && ev.answer_checks.length) parts.push(`<div class="ev-block"><h3>Answer checks</h3><p class="fine">The first draft of this answer failed these checks and was rewritten:</p><ul class="facts">${ev.answer_checks.map((f) => `<li>${esc(f)}</li>`).join("")}</ul></div>`);
    if (ev.tool_calls.length) parts.push(`<div class="ev-block steps"><h3>Agent steps</h3>${ev.tool_calls.map((t) => `<code>${esc(t.tool)}(${esc(JSON.stringify(t.args))})</code>`).join("")}</div>`);
    $("evidence").innerHTML = parts.join("") || `<div class="evidence-empty"><p>This answer did not use any data.</p></div>`;
  }

  // ---- actions ------------------------------------------------------------------------
  function newChat() {
    activeId = null; selected = null;
    closeDrawers(); render(); $("input").focus();
  }

  function openChat(id) {
    activeId = id;
    const chat = active();
    selected = chat && chat.turns.length ? chat.turns.length - 1 : null;
    closeDrawers(); render();
  }

  function deleteChat(id) {
    const chat = chats.find((c) => c.id === id);
    if (!chat || !confirm(`Delete “${chat.title}”? This cannot be undone.`)) return;
    chats = chats.filter((c) => c.id !== id); save();
    if (activeId === id) { activeId = null; selected = null; }
    render();
  }

  async function send(text) {
    if (busy) return;
    busy = true; $("send").disabled = true;
    let chat = active();
    if (!chat) {
      chat = { id: crypto.randomUUID ? crypto.randomUUID() : String(Date.now()), sessionId: null, title: text.length > 60 ? text.slice(0, 57) + "…" : text, updatedAt: Date.now(), turns: [] };
      chats.push(chat); activeId = chat.id;
    }
    const turn = { q: text, pending: true };
    chat.turns.push(turn); chat.updatedAt = Date.now();
    render();
    try {
      const res = await fetch("api/chat", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ message: text, session_id: chat.sessionId }) });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || `The server answered ${res.status}.`);
      chat.sessionId = body.session_id;
      turn.a = body.answer; turn.evidence = body.evidence; turn.fallback = !!(body.meta && body.meta.fallback);
      selected = chat.turns.length - 1;
    } catch (err) {
      turn.error = `Something went wrong: ${err.message} You can ask again.`;
    } finally {
      delete turn.pending; chat.updatedAt = Date.now();
      save(); render();
      busy = false; $("send").disabled = false;
    }
  }

  // ---- drawers (narrow screens) ---------------------------------------------------------
  // Wide screens: the sources panel is a column that collapses (open by default).
  // Narrower screens: it is a drawer over the chat.
  // The chat-history sidebar works the same way below 820px.
  const drawerMode = matchMedia("(max-width: 1200px)");
  const sidebarDrawerMode = matchMedia("(max-width: 820px)");

  function setDrawer(name, open) {
    app.classList.toggle(name + "-open", open);
    $("scrim").hidden = !(app.classList.contains("sidebar-open") || app.classList.contains("evidence-open"));
  }
  function closeDrawers() { setDrawer("sidebar", false); setDrawer("evidence", false); }

  function showEvidence(open) {
    if (drawerMode.matches) setDrawer("evidence", open);
    else app.classList.toggle("evidence-collapsed", !open);
  }
  function showSidebar(open) {
    if (sidebarDrawerMode.matches) setDrawer("sidebar", open);
    else app.classList.toggle("sidebar-collapsed", !open);
    (open ? $("closeSidebar") : $("openSidebar")).focus({ preventScroll: true });
  }

  // ---- events -------------------------------------------------------------------------------
  const input = $("input");
  const autosize = () => { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 180) + "px"; };
  input.addEventListener("input", autosize);
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("form").requestSubmit(); } });
  $("form").addEventListener("submit", (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text || busy) return;
    input.value = ""; autosize(); send(text);
  });
  $("suggestions").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) send(b.textContent.trim()); });
  $("newChat").addEventListener("click", newChat);
  $("history").addEventListener("click", (e) => {
    const del = e.target.closest("[data-delete]");
    if (del) return deleteChat(del.dataset.delete);
    const item = e.target.closest("[data-id]");
    if (item) openChat(item.dataset.id);
  });
  $("messages").addEventListener("click", (e) => {
    const chip = e.target.closest("[data-turn]");
    if (!chip) return;
    selected = Number(chip.dataset.turn);
    renderChat(); renderEvidence();
    showEvidence(true);
  });
  $("openSidebar").addEventListener("click", () => showSidebar(true));
  $("closeSidebar").addEventListener("click", () => showSidebar(false));
  $("closeEvidence").addEventListener("click", () => showEvidence(false));
  $("scrim").addEventListener("click", closeDrawers);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawers(); });

  render();
})();
