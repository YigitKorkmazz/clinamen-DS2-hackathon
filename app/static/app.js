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
  let openForm = null; // {turn, option}: the "Other" / date-range field shown under a question
  let shown = { chat: null, turns: 0 }; // what is already on screen: only newer messages animate in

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

  // ---- clarifying questions ----------------------------------------------------------
  // A question is open until it is answered, replaced by a newer turn, or closed by the server.
  const isOpen = (t) => t && t.clar && !t.answered && !t.closed;
  function openQuestionIndex(chat) {
    if (!chat) return -1;
    for (let i = chat.turns.length - 1; i >= 0; i--) {
      const t = chat.turns[i];
      if (t.clar) return isOpen(t) ? i : -1;
      if (t.a !== undefined) return -1; // answered later: older questions are stale
    }
    return -1;
  }

  function renderQuestion(t, i, live) {
    const c = t.clar;
    const ui = { from: "From", to: "To", continue: "Continue", your_answer: "Your answer",
      choose_hint: "Choose an option, or type your answer below.", data_range: "Available data", ...c.ui };
    const qid = `q-${i}`;
    const note = c.note ? `<p class="clarify-note" role="alert">${icon.alert}<span>${esc(c.note)}</span></p>` : "";
    const buttons = c.options.map((o) => {
      const chosen = t.answered === o.id;
      const expanded = o.input !== "none" ? ` aria-expanded="${!!(openForm && openForm.turn === i && openForm.option === o.id)}"` : "";
      return `<button type="button" class="choice${chosen ? " chosen" : ""}" data-q="${i}" data-option="${esc(o.id)}"
        aria-pressed="${chosen}"${expanded}${live ? "" : " disabled"}>${esc(o.label)}</button>`;
    }).join("");
    let form = "";
    if (live && openForm && openForm.turn === i) {
      const o = c.options.find((x) => x.id === openForm.option);
      if (o && o.input === "date_range") {
        const lim = `${c.date_min ? ` min="${esc(c.date_min)}"` : ""}${c.date_max ? ` max="${esc(c.date_max)}"` : ""}`;
        form = `<form class="choice-form" data-q="${i}" data-option="${esc(o.id)}" novalidate>
          <label>${esc(ui.from)}<input type="date" name="start" required${lim}></label>
          <label>${esc(ui.to)}<input type="date" name="end" required${lim}></label>
          <button type="submit" class="choice-submit">${esc(ui.continue)}</button>
          ${c.date_min && c.date_max ? `<p class="form-hint">${esc(ui.data_range)}: ${esc(c.date_min)} → ${esc(c.date_max)}</p>` : ""}
          <p class="form-error" role="alert"></p></form>`;
      } else if (o) {
        form = `<form class="choice-form" data-q="${i}" data-option="${esc(o.id)}" novalidate>
          <label class="sr-only" for="other-${i}">${esc(ui.your_answer)}</label>
          <input id="other-${i}" type="text" name="text" maxlength="500" autocomplete="off" placeholder="${esc(ui.your_answer)}…" required>
          <button type="submit" class="choice-submit">${esc(ui.continue)}</button>
          <p class="form-error" role="alert"></p></form>`;
      }
    }
    const status = t.notice ? `<p class="clarify-hint">${esc(t.notice)}</p>`
      : live ? `<p class="clarify-hint">${esc(ui.choose_hint)}</p>` : "";
    return `${note}<p class="clarify-q" id="${qid}">${esc(c.question)}</p>
      <div class="choices" role="group" aria-labelledby="${qid}">${buttons}</div>${form}${status}`;
  }

  // ---- conversation -------------------------------------------------------------
  function renderChat() {
    const chat = active();
    const turns = chat ? chat.turns : [];
    const open = openQuestionIndex(chat);
    $("welcome").hidden = turns.length > 0;
    $("chatTitle").textContent = chat ? chat.title : "New conversation";
    $("input").placeholder = open >= 0 ? (turns[open].clar.ui?.choose_hint || "Choose an option above, or type your answer…") : "Ask about air quality in English…";
    const seen = shown.chat === activeId ? shown.turns : turns.length; // opening a saved chat: no animation
    shown = { chat: activeId, turns: turns.length };
    $("messages").innerHTML = turns.map((t, i) => {
      const fresh = i >= seen ? " new" : "";
      const user = `<li class="msg user${fresh}">${esc(t.q)}</li>`;
      let body;
      if (t.pending) body = `<div class="typing" aria-label="Thinking"><span></span><span></span><span></span></div>`;
      else if (t.error) body = `<p>${esc(t.error)}</p>`;
      else if (t.clar) body = renderQuestion(t, i, i === open && !busy);
      else body = (t.settled ? `<div class="settled" aria-label="Selected parameters">${Object.values(t.settled).map((v) => `<span>${esc(v)}</span>`).join("")}</div>` : "") + renderText(t.a);
      const ev = t.evidence;
      // Data notes are written by the code that fetched the data, not by the model.
      const notes = ev && !t.pending && ev.warnings.length
        ? `<ul class="answer-notes" aria-label="Data notes">${ev.warnings.map((w) => `<li>${icon.alert}<span>${esc(w)}</span></li>`).join("")}</ul>` : "";
      const tools = ev && !t.pending ? `
        <div class="answer-tools">
          <button class="chip" type="button" data-turn="${i}" aria-pressed="${i === selected}">${icon.layers}Sources · ${ev.sources.length}</button>
          ${t.fallback ? `<span class="chip warn-chip">Computed facts shown</span>` : ""}
        </div>` : "";
      const agentFresh = fresh || (t.arrived ? " new" : "");
      return user + `<li class="msg agent${agentFresh}${t.error ? " error" : ""}${t.clar ? " clarify" : ""}"><div class="avatar" aria-hidden="true">${icon.swerve}</div><div class="answer">${body}${notes}${tools}</div></li>`;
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
    if (turn && turn.clar) { // a question is not a result: show no older charts or sources as its evidence
      $("evidence").innerHTML = `<div class="evidence-empty"><div class="arch" aria-hidden="true"></div><p>No analysis has run yet.</p>
        <p class="fine">Answer the question in the chat; the data behind the answer will appear here.</p></div>`;
      return;
    }
    const ev = turn && turn.evidence;
    if (!ev) { $("evidence").innerHTML = EMPTY_EVIDENCE; return; }
    const ORIGIN = { api: "Connector API", cache: "Cached API call", sample: "Sample data" };
    const parts = [];
    const CHOICE = { period: "Period", metric: "Ranked by", pollutant: "Pollutant", sensor: "Sensor" };
    if (turn.settled && Object.keys(turn.settled).length) parts.push(`<div class="ev-block"><h3>Your choices</h3><table class="ev-table">${
      Object.entries(turn.settled).map(([k, v]) => `<tr><th scope="row">${esc(CHOICE[k] || k)}</th><td>${esc(v)}</td></tr>`).join("")}</table></div>`);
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

  // One request at a time: `busy` blocks the composer and every option button until the server answers.
  async function post(payload, shown, from) {
    if (busy) return;
    busy = true; $("send").disabled = true; openForm = null;
    let chat = active();
    if (!chat) {
      chat = { id: crypto.randomUUID ? crypto.randomUUID() : String(Date.now()), sessionId: null, title: shown.length > 60 ? shown.slice(0, 57) + "…" : shown, updatedAt: Date.now(), turns: [] };
      chats.push(chat); activeId = chat.id;
    }
    const source = from !== undefined ? chat.turns[from] : null;
    const turn = { q: shown, pending: true };
    chat.turns.push(turn); chat.updatedAt = Date.now();
    render();
    let stale = false;
    try {
      const res = await fetch("api/chat", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...payload, session_id: chat.sessionId }) });
      const body = await res.json().catch(() => ({}));
      if (res.status === 409) { stale = true; throw new Error(body.detail || "This question is no longer open."); }
      if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : `The server answered ${res.status}.`);
      chat.sessionId = body.session_id;
      chat.turns.forEach((t) => { if (t !== turn && isOpen(t)) t.closed = true; }); // the server keeps one open question
      if (body.type === "clarification") turn.clar = body.clarification;
      else { turn.a = body.answer; turn.evidence = body.evidence; turn.settled = body.settled || null; turn.fallback = !!(body.meta && body.meta.fallback); }
      selected = chat.turns.length - 1;
    } catch (err) {
      if (stale && source) { // an old option: nothing was run, so do not leave a turn for it
        chat.turns.splice(chat.turns.indexOf(turn), 1);
        source.closed = true; source.notice = err.message;
      } else {
        if (source) delete source.answered; // the server keeps the question open after a failed run
        turn.error = `Something went wrong: ${err.message} You can try again.`;
      }
    } finally {
      delete turn.pending; chat.updatedAt = Date.now();
      busy = false; $("send").disabled = false;
      turn.arrived = true; render(); delete turn.arrived; // animate the reply once, not on later redraws
      save();
    }
  }

  const send = (text) => post({ message: text }, text);

  function answerQuestion(i, optionId, extra = {}, shown) {
    const chat = active();
    const t = chat && chat.turns[i];
    if (busy || !isOpen(t) || i !== openQuestionIndex(chat)) return;
    const option = t.clar.options.find((o) => o.id === optionId);
    if (!option) return;
    t.answered = optionId; // marks the question answered at once: a second click does nothing
    post({ reply: { clarification_id: t.clar.id, option_id: optionId, ...extra } }, shown || option.label, i);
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
    const choice = e.target.closest(".choice");
    if (choice) {
      if (choice.disabled || busy) return;
      const i = Number(choice.dataset.q);
      const option = active().turns[i].clar.options.find((o) => o.id === choice.dataset.option);
      if (option.input === "none") return answerQuestion(i, option.id);
      openForm = openForm && openForm.turn === i && openForm.option === option.id ? null : { turn: i, option: option.id };
      renderChat();
      const field = document.querySelector(`.choice-form[data-q="${i}"] input`);
      if (field) field.focus();
      return;
    }
    const chip = e.target.closest("[data-turn]");
    if (!chip) return;
    selected = Number(chip.dataset.turn);
    renderChat(); renderEvidence();
    showEvidence(true);
  });
  $("messages").addEventListener("submit", (e) => {
    const form = e.target.closest(".choice-form");
    if (!form) return;
    e.preventDefault();
    const i = Number(form.dataset.q), option = form.dataset.option;
    const ui = active().turns[i].clar.ui || {};
    const error = (msg) => { form.querySelector(".form-error").textContent = msg; };
    if (option === "date_range") {
      const start = form.start.value, end = form.end.value;
      if (!start || !end) return error(ui.missing_dates || "Please choose both dates.");
      if (end < start) return error(ui.reversed_dates || "The end date is before the start date.");
      if ((form.start.min && start < form.start.min) || (form.end.max && end > form.end.max)) return error(`${ui.data_range || "Available data"}: ${form.start.min} → ${form.end.max}`);
      return answerQuestion(i, option, { start_date: start, end_date: end }, `${start} to ${end}`);
    }
    const text = form.text.value.trim();
    if (!text) return error(ui.missing_answer || "Please type your answer.");
    answerQuestion(i, option, { text }, text);
  });
  $("messages").addEventListener("keydown", (e) => {
    const choice = e.target.closest(".choice");
    if (choice && ["ArrowRight", "ArrowLeft", "ArrowDown", "ArrowUp"].includes(e.key)) { // move between options
      const all = [...choice.parentElement.querySelectorAll(".choice:not([disabled])")];
      const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : -1;
      all[(all.indexOf(choice) + step + all.length) % all.length].focus();
      e.preventDefault();
    } else if (e.key === "Escape" && e.target.closest(".choice-form")) {
      const i = openForm && openForm.turn, opt = openForm && openForm.option;
      openForm = null; renderChat();
      const back = document.querySelector(`.choice[data-q="${i}"][data-option="${opt}"]`);
      if (back) back.focus();
      e.stopPropagation();
    }
  });
  $("openSidebar").addEventListener("click", () => showSidebar(true));
  $("closeSidebar").addEventListener("click", () => showSidebar(false));
  $("closeEvidence").addEventListener("click", () => showEvidence(false));
  $("scrim").addEventListener("click", closeDrawers);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawers(); });

  render();
})();
