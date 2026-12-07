// Call agent: the page's behavior.
//
// The server owns all state. This page polls GET /api/state, re-renders when its `version`
// changes, and sends what you type (or what a button means, e.g. "call", "test 212 555 0199")
// to POST /api/send. Past sessions are fetched separately and shown read-only.
"use strict";

// ---- Helpers ---------------------------------------------------------------------------------
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ESCAPES[c]);
const inline = (s) => esc(s).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/`([^`]+)`/g, "<code>$1</code>");
const capitalize = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const prettyKey = (k) => capitalize(k.replace(/_/g, " "));
const prettyVal = (v) => (v === true ? "Yes" : v === false ? "No" : String(v));

/** Minimal markdown for briefs: headings, bullet and numbered lists, paragraphs, bold, code. */
function markdown(text) {
  let html = "", list = null;
  const close = () => { if (list) { html += `</${list}>`; list = null; } };
  const open = (kind) => { if (list !== kind) { close(); html += `<${kind}>`; list = kind; } };
  for (const raw of String(text).split("\n")) {
    const line = raw.trimEnd();
    let m;
    if (!line.trim()) { close(); continue; }
    if ((m = line.match(/^(#{1,3})\s+(.*)/))) { close(); const h = m[1].length + 2; html += `<h${h}>${inline(m[2])}</h${h}>`; continue; }
    if ((m = line.match(/^\s*[-*]\s+(.*)/))) { open("ul"); html += `<li>${inline(m[1])}</li>`; continue; }
    if ((m = line.match(/^\s*\d+[.)]\s+(.*)/))) { open("ol"); html += `<li>${inline(m[1])}</li>`; continue; }
    close(); html += `<p>${inline(line)}</p>`;
  }
  close();
  return html;
}

function fmtDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d)) return "";
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric" }) + ", " +
         d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
}

/** A value remembered in this browser (best effort: storage can be unavailable). */
const remembered = {
  get(key) { try { return localStorage.getItem(key) || ""; } catch (e) { return ""; } },
  set(key, value) { try { localStorage.setItem(key, value); } catch (e) { /* not essential */ } },
};
const LAST_TEST_NUMBER = "lastTestNumber";

// ---- Server API ------------------------------------------------------------------------------
const UNREACHABLE = "Couldn't reach the app. Is it still running?";

const api = {
  async get(path) { return (await fetch(path)).json(); },
  async post(path, body) {
    const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" },
                                  body: JSON.stringify(body || {}) });
    return r.json();
  },
};

// ---- State -----------------------------------------------------------------------------------
const el = {
  messages: $("#messages"), log: $("#log"), input: $("#input"), send: $("#sendBtn"),
  state: $("#state"), sessions: $("#sessions"), newBtn: $("#newBtn"),
};

let S = { version: -1, messages: [] };   // the current session, as the server last described it
let viewing = null;                      // a past session shown read-only, or null
let editing = false;                     // the brief is open in the editor: don't re-render over it
let sessions = [];                       // the History list

const EXAMPLE = "My garbage company (Waste Management) didn't pick up all my yard waste on Tuesday, even though town ordinance requires them to collect it within a week. I don't want to wait for next week's pickup. Call them, get a pickup scheduled this week, and try to get a credit. Start cooperative; it can get professionally aggressive if needed.";

const STATE_LABEL = { new: "", questions: "· answering questions", ready: "· brief ready", calling: "· call in progress", done: "· call finished" };
const PLACEHOLDER = {
  new: "Describe the call you want made…",
  questions: "Answer in one message, in any order. Skip anything you don't know.",
  ready: "Ask for changes (e.g. “don't ask for a credit”), or use the buttons above",
  calling: "Call in progress…",
  done: "Describe another call…",
};

let lastListRefresh = 0;
function apply(next) {
  if (next && next.locked) {          // this tab is from an earlier run of the app
    el.messages.innerHTML = `<div class="error">${esc(next.message)}</div>`;
    return;
  }
  const changed = next.version !== S.version || next.id !== S.id;
  S = next;
  if (!changed) return;
  render();
  // Keep the History list in step with the current session (at most every 2 seconds).
  const now = Date.now();
  if (now - lastListRefresh > 2000) { lastListRefresh = now; refreshSessions(); }
  else setTimeout(() => { if (Date.now() - lastListRefresh >= 2000) { lastListRefresh = Date.now(); refreshSessions(); } }, 2100);
}

async function post(path, body) { apply(await api.post(path, body)); }

async function poll() {
  try { apply(await api.get("/api/state")); } catch (e) { /* server restarting */ }
  setTimeout(poll, S.busy || S.state === "calling" ? 1000 : 2500);
}

// ---- Rendering: the conversation ---------------------------------------------------------------
function render() {
  if (editing) return;
  if (viewing) return renderViewing();
  const log = el.log;
  const nearBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 120;
  el.state.textContent = STATE_LABEL[S.state] || "";

  if (!S.messages.length) {
    el.messages.innerHTML = `<div class="empty"><h2>What call should I make?</h2>
      <div>Describe it like you'd tell a friend: who to call, what happened, what you want, how hard to push.</div>
      <div class="example" id="example">${esc(EXAMPLE)}</div></div>`;
    $("#example").onclick = () => { el.input.value = EXAMPLE; autosize(); el.input.focus(); };
  } else {
    const lastBriefId = [...S.messages].reverse().find((m) => m.role === "brief")?.id;
    const actionable = S.state === "ready" && !S.busy;
    el.messages.innerHTML = S.messages.map((m) => view(m, actionable && m.id === lastBriefId)).join("");
  }
  if (S.busy && S.state !== "calling") {
    const msg = S.messages.length <= 1 ? "Planning. Looking things up can take a minute" : "Working on it";
    el.messages.insertAdjacentHTML("beforeend", `<div class="typing">${msg}<span>.</span><span>.</span><span>.</span></div>`);
  }
  wirePlanActions();

  const locked = S.busy || S.state === "calling";
  el.input.disabled = locked; el.send.disabled = locked;
  el.newBtn.disabled = S.state === "calling";
  el.input.placeholder = PLACEHOLDER[S.state] || "";
  if (nearBottom) log.scrollTop = log.scrollHeight;
}

function renderViewing() {
  el.state.textContent = "· viewing a past session";
  const v = viewing;
  const when = fmtDate(v.created);
  const hasReport = (v.messages || []).some((m) => m.role === "report");
  const older = v.older ? ` · from before history was added, so only the saved plan${hasReport ? " and report are" : " is"} shown` : "";
  el.messages.innerHTML = `<div class="readonly"><span><strong>Read only</strong>${when ? " · " + esc(when) : ""}${older}</span>
      <span class="banner-btns"><button id="delViewBtn">Delete</button><button id="backBtn">Back to current</button></span></div>` +
    (v.messages || []).map((m) => view(m, false)).join("");
  $("#backBtn").onclick = backToCurrent;
  $("#delViewBtn").onclick = () => deleteSession(v.id);
  el.input.disabled = true; el.send.disabled = true;
  el.input.placeholder = "Read only. Press “Back to current” to keep working.";
}

// ---- Rendering: one message per role -----------------------------------------------------------
const VIEWS = {
  you: (m) => `<div class="you">${esc(m.text)}</div>`,
  agent: (m) => `<div class="agent">${inline(m.text)}</div>`,
  note: (m) => `<div class="note">${inline(m.text)}</div>`,
  status: (m) => `<div class="status"><span>${inline(m.text)}</span><span class="time">${esc(m.time)}</span></div>`,
  error: (m) => `<div class="error">${esc(m.text)}</div>`,
  questions: questionsView,
  brief: briefView,
  report: reportView,
};

function view(m, active) { return (VIEWS[m.role] || (() => ""))(m, active); }

function questionsView(m) {
  const items = (m.questions || []).map((q) =>
    `<li>${inline(q.question)}${q.why ? ` <span class="why">(${esc(q.why)})</span>` : ""}</li>`).join("");
  return `<div class="card questions">
      ${m.text ? `<div>${inline(m.text)}</div>` : ""}
      <ol>${items}</ol>
      <div class="hint">Answer below in one message. Skip anything you don't know.</div></div>`;
}

function briefView(m, active) {
  const extras = [];
  if ((m.verify || []).length) {
    extras.push(`<div class="callout"><strong>Double-check before calling</strong><ul>${m.verify.map((v) => `<li>${inline(v)}</li>`).join("")}</ul></div>`);
  }
  if ((m.warnings || []).length) extras.push(`<div class="callout">${m.warnings.map(inline).join("<br>")}</div>`);
  return `<div class="card" data-brief="${m.id}">
      <div class="label">Call plan${m.text ? ` · ${esc(m.text)}` : ""}</div>
      <dl class="meta">
        <dt>Number</dt><dd>${esc(m.number || "(none yet)")}${m.source ? ` <span class="why">(${esc(m.source)})</span>` : ""}</dd>
        ${m.handoff ? `<dt>Handoff</dt><dd>${esc(m.handoff.text)}</dd>` : ""}
        ${m.path ? `<dt>Saved as</dt><dd>${esc(m.path)}</dd>` : ""}
      </dl>
      ${extras.join("")}
      <div class="md">${markdown(m.brief)}</div>
      ${active ? planActions(m) : ""}
    </div>`;
}

function planActions(m) {
  const handoffAllowed = m.handoff && m.handoff.allowed;
  const handoffButton = m.handoff
    ? `<button data-send="${handoffAllowed ? "handoff off" : "handoff on"}">${handoffAllowed ? "Turn handoff off" : "Turn handoff on"}</button>`
    : "";
  return `<div class="actions">
      <button class="primary" data-send="call" ${S.number ? "" : "disabled"}>Call ${esc(S.number || "")}</button>
      <button class="test" data-test>Test call…</button>
      <button data-edit>Edit brief</button>
      <button data-number>Change number</button>
      ${handoffButton}
    </div>
    <div class="hint">Nothing is dialed until you press Call. You can also type changes below, like “make it less pushy”.</div>`;
}

function reportView(m) {
  const outcome = Object.entries(m.outcome || {}).filter(([, v]) => v !== "" && v !== null && v !== undefined);
  return `<div class="card">
      <div class="label">Call report${m.test ? `<span class="badge">TEST</span>` : ""}</div>
      <div class="summary">${esc(m.text)}</div>
      ${m.handoff_note ? `<div class="callout">${esc(m.handoff_note)}</div>` : ""}
      ${outcome.length ? `<dl class="meta">${outcome.map(([k, v]) => `<dt>${esc(prettyKey(k))}</dt><dd>${esc(prettyVal(v))}</dd>`).join("")}</dl>` : ""}
      <dl class="meta">
        ${m.recording ? `<dt>Recording</dt><dd><a href="${esc(m.recording)}" target="_blank" rel="noopener">Listen</a></dd>` : ""}
        <dt>Ended</dt><dd>${esc(m.ended || "?")}${m.cost != null ? ` · $${esc(m.cost)}` : ""}</dd>
        <dt>Saved as</dt><dd>${esc(m.path)}</dd>
      </dl>
      ${m.transcript ? `<details><summary>Transcript</summary><pre>${esc(m.transcript)}</pre></details>` : ""}
    </div>`;
}

// ---- Plan card actions -------------------------------------------------------------------------
function wirePlanActions() {
  $$("[data-send]", el.messages).forEach((b) => (b.onclick = () => send(b.dataset.send)));
  $$("[data-test]", el.messages).forEach((b) => (b.onclick = askTestCall));
  $$("[data-number]", el.messages).forEach((b) => (b.onclick = () => {
    const n = prompt("Number to call:", S.number || "");
    if (n) send("number " + n);
  }));
  $$("[data-edit]", el.messages).forEach((b) => (b.onclick = () => startEdit(b.closest(".card"))));
}

function askTestCall() {
  const n = prompt("Test call: which number should the agent call instead?\n" +
                   "(Yours, or a friend's who agreed to play the other side.)", remembered.get(LAST_TEST_NUMBER));
  if (!n || !n.trim()) return;
  remembered.set(LAST_TEST_NUMBER, n.trim());
  send("test " + n.trim());
}

function startEdit(card) {
  editing = true;
  $(".md", card).outerHTML = `<textarea class="edit">${esc(S.brief)}</textarea>`;
  $(".actions", card).innerHTML = `<button class="primary" data-save>Save</button><button data-cancel>Cancel</button>`;
  $("[data-save]", card).onclick = async () => {
    const text = $("textarea", card).value;
    editing = false;
    await post("/api/brief", { text });
  };
  $("[data-cancel]", card).onclick = () => { editing = false; render(); };
}

// ---- History sidebar ---------------------------------------------------------------------------
function renderSessions() {
  if (!sessions.length) { el.sessions.innerHTML = `<div class="empty-list">Past sessions will show up here.</div>`; return; }
  el.sessions.innerHTML = sessions.map((s) => {
    const active = viewing ? viewing.id === s.id : s.current;
    const date = fmtDate(s.created);
    const chip = s.current ? "Current · " + s.status : capitalize(s.status);
    return `<div class="row-item">
      <button class="item${active ? " active" : ""}" data-sid="${esc(s.id)}" data-current="${s.current ? 1 : ""}" title="${esc(s.title)}">
        <span class="t">${esc(s.title)}</span>
        <span class="m">${esc(date)}${date ? " · " : ""}<span class="chip ${esc(s.status.replace(/ /g, "-"))}">${esc(chip)}</span></span>
      </button>
      <button class="del" data-del="${esc(s.id)}" title="Delete this session" aria-label="Delete ${esc(s.title)}">✕</button>
    </div>`;
  }).join("");
  $$(".item", el.sessions).forEach((b) => (b.onclick = () => openSession(b.dataset.sid, !!b.dataset.current)));
  $$("[data-del]", el.sessions).forEach((b) => (b.onclick = (e) => { e.stopPropagation(); deleteSession(b.dataset.del); }));
}

async function refreshSessions() {
  try { sessions = (await api.get("/api/sessions")).sessions || []; } catch (e) { return; }
  renderSessions();
}

async function openSession(id, isCurrent) {
  if (isCurrent) {
    viewing = null;
  } else {
    const r = await fetch("/api/session/" + encodeURIComponent(id));
    if (!r.ok) { alert("Couldn't open that session."); return; }
    viewing = await r.json();
  }
  editing = false;
  if (window.innerWidth <= 860) document.body.classList.remove("side-open");
  render(); renderSessions();
  el.log.scrollTop = viewing ? 0 : el.log.scrollHeight;
}

async function deleteSession(id) {
  const s = sessions.find((x) => x.id === id);
  const name = s ? `“${s.title}”` : "this session";
  if (!confirm(`Delete ${name}?\n\nThis permanently removes its conversation, call plan and call report ` +
               `(including the transcript) from your computer. This can't be undone.`)) return;
  let res;
  try { res = await api.post("/api/session/delete", { id }); } catch (e) { res = { ok: false, message: UNREACHABLE }; }
  if (!res.ok) { alert(res.message || "Couldn't delete that session."); return; }
  if (viewing && viewing.id === id) viewing = null;
  await refreshSessions();
  try { apply(await api.get("/api/state")); } catch (e) { /* shown on next poll */ }
  render();
}

function backToCurrent() { viewing = null; render(); renderSessions(); el.log.scrollTop = el.log.scrollHeight; }

// ---- Composer ----------------------------------------------------------------------------------
async function send(text) {
  text = (text ?? el.input.value).trim();
  if (!text) return;
  if (text === el.input.value.trim()) { el.input.value = ""; autosize(); }
  await post("/api/send", { text });
}

function autosize() { el.input.style.height = "auto"; el.input.style.height = Math.min(el.input.scrollHeight, 220) + "px"; }

// ---- Settings dialog (also the first-run setup) ------------------------------------------------
const settingsDialog = (() => {
  let settings = null, firstRun = false;
  const d = { modal: $("#modal"), title: $("#mTitle"), intro: $("#mIntro"), form: $("#mForm"),
              msg: $("#mMsg"), save: $("#mSave"), force: $("#mForce"), cancel: $("#mCancel") };

  async function load() {
    try { settings = await api.get("/api/settings"); } catch (e) { return; }
    if (!settings.configured) open(true);
  }

  function open(isFirstRun) {
    firstRun = isFirstRun;
    d.title.textContent = firstRun ? "Set up your keys" : "Settings";
    const where = settings.store !== ".env file"
      ? `They're stored encrypted in your ${settings.store}`
      : "They're stored in a file named .env in this folder, readable only by your account (install the keyring library to store them encrypted instead)";
    d.intro.textContent = firstRun
      ? `Before your first call, add these three. ${where}, and are only ever sent to OpenAI and Vapi.`
      : `${where}. Leave a field blank to keep what's saved; new values are checked with OpenAI and Vapi before saving.`;
    d.form.innerHTML = settings.fields.map(fieldHtml).join("") + voiceFieldHtml();
    $("#hearBtn").onclick = () => hearVoice();
    const syncTone = () => {
      const v = (settings.voices || []).find((x) => x.id === $("#f_voice").value);
      $("#toneRow").hidden = !(v && v.emotive);
    };
    $("#f_voice").onchange = syncTone; syncTone();
    $$("[data-show]", d.form).forEach((b) => (b.onclick = () => {
      const i = $("#f_" + b.dataset.show), hide = i.type === "text";
      i.type = hide ? "password" : "text"; b.textContent = hide ? "Show" : "Hide";
    }));
    setMessage("", "");
    d.force.hidden = true;
    d.cancel.hidden = firstRun;
    d.save.disabled = false; d.save.textContent = "Check and save";
    d.modal.hidden = false;
    ($("input[placeholder='Paste key']", d.form) || $("input", d.form)).focus();
  }

  function fieldHtml(f) {
    const secret = f.secret && f.name !== "VAPI_PHONE_NUMBER_ID";
    const placeholder = f.optional ? "e.g. 585 555 0123"
      : f.set ? `Saved (${f.masked}). Leave blank to keep.` : (secret ? "Paste key" : "Paste the ID");
    return `<div class="field" data-name="${f.name}">
      <label for="f_${f.name}">${esc(f.label)}</label>
      <div class="row">
        <input id="f_${f.name}" name="${f.name}" type="${secret ? "password" : "text"}" placeholder="${esc(placeholder)}" spellcheck="false" value="${esc(f.optional ? (f.value || "") : "")}">
        ${secret ? `<button type="button" data-show="${f.name}">Show</button>` : ""}
      </div>
      <div class="where">${f.optional ? "" : "Find it: "}${esc(f.where)}</div>
      <div class="check"></div>
    </div>`;
  }

  function voiceFieldHtml() {
    return `<hr>
    <div class="field" data-name="voice">
      <label for="f_voice">Voice on calls</label>
      <div class="row">
        <select id="f_voice" name="voice">${voiceOptions()}</select>
        <button type="button" id="hearBtn">Hear it</button>
      </div>
      <label class="toggle" id="toneRow"><input type="checkbox" id="f_emotion_tags" name="emotion_tags"${settings.emotion_tags ? " checked" : ""}>
        Change tone of voice as it escalates (calm → firm → frustrated)</label>
      <div class="where">Hear it rings ${settings.handoff_phone ? esc(settings.handoff_phone) : "your phone"}. Say hello when you answer and the voice introduces itself (a few cents; it hangs up on its own).</div>
      <div class="check" id="hearMsg"></div>
    </div>`;
  }

  function voiceOptions() {
    const option = (v) => `<option value="${esc(v.id)}"${v.id === settings.voice ? " selected" : ""}>${esc(v.name)}: ${esc(v.desc)}</option>`;
    const vs = settings.voices || [];
    return `<optgroup label="Vapi voices">${vs.filter((v) => v.provider === "vapi").map(option).join("")}</optgroup>` +
           `<optgroup label="Cartesia (expressive)">${vs.filter((v) => v.provider === "cartesia").map(option).join("")}</optgroup>`;
  }

  async function hearVoice(number) {
    const btn = $("#hearBtn"), msg = $("#hearMsg"), voice = $("#f_voice").value;
    btn.disabled = true; msg.className = "check"; msg.textContent = "Starting the call…";
    let res;
    try {
      res = await api.post("/api/voice-preview", { voice, number: number || "", emotion_tags: $("#f_emotion_tags").checked });
    } catch (e) { res = { ok: false, message: UNREACHABLE }; }
    if (res.need_number) {
      btn.disabled = false; msg.textContent = "";
      const n = prompt("Which phone should ring so you can hear " + voice + "?\n" +
                       "(Tip: add your phone in Settings for handoffs and it'll be used automatically.)", remembered.get(LAST_TEST_NUMBER));
      if (n && n.trim()) { remembered.set(LAST_TEST_NUMBER, n.trim()); return hearVoice(n.trim()); }
      return;
    }
    msg.className = "check " + (res.ok ? "ok" : "bad");
    msg.textContent = (res.ok ? "✓ " : "✗ ") + res.message;
    setTimeout(() => { btn.disabled = false; }, res.ok ? 8000 : 0);   // avoid double calls
  }

  function close() { d.modal.hidden = true; el.input.focus(); }

  function setMessage(text, kind) { d.msg.textContent = text; d.msg.className = "msg" + (kind ? " " + kind : ""); }

  function showChecks(results) {
    for (const f of settings.fields) {
      const r = (results || {})[f.name], out = $(`.field[data-name="${f.name}"] .check`, d.form);
      if (!r) { out.textContent = ""; continue; }
      out.className = "check " + (r.ok === true ? "ok" : r.ok === false ? "bad" : "unknown");
      out.textContent = (r.ok === true ? "✓ " : r.ok === false ? "✗ " : "? ") + r.message;
    }
  }

  async function save(force) {
    const values = {};
    $$("input, select", d.form).forEach((i) => (values[i.name] = i.type === "checkbox" ? i.checked : i.value.trim()));
    d.save.disabled = true; d.force.hidden = true; d.save.textContent = "Checking…";
    setMessage("", "");
    let res;
    try { res = await api.post("/api/settings", { values, force }); } catch (e) { res = { saved: false, error: UNREACHABLE }; }
    d.save.disabled = false; d.save.textContent = "Check and save";
    showChecks(res.results);
    if (res.error) { setMessage(res.error, "bad"); return; }
    if (!res.saved) {
      setMessage("Some values didn't check out. Fix them, or save anyway if you're sure.", "bad");
      d.force.hidden = !res.can_force;
      return;
    }
    settings = res;
    const from = res.results && res.results.from_number;
    setMessage(`Saved to your ${res.stored_in || "settings"}.` + (from ? ` Calls will come from ${from}.` : ""), "ok");
    setTimeout(close, firstRun ? 1800 : 1200);
  }

  d.save.onclick = () => save(false);
  d.force.onclick = () => save(true);
  d.cancel.onclick = close;
  d.form.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); save(false); } });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !d.modal.hidden && !firstRun) close(); });

  return {
    load,
    async show() { await load(); if (settings) open(!settings.configured); },
  };
})();

// ---- Boot ------------------------------------------------------------------------------------
el.input.addEventListener("input", autosize);
el.input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); } });
el.send.onclick = () => send();
el.newBtn.onclick = async () => {
  if (S.messages.length && !confirm("Start a new call? This session stays in History.")) return;
  viewing = null;
  await post("/api/reset");
  refreshSessions();
};
$("#sideBtn").onclick = () => { document.body.classList.toggle("side-open"); refreshSessions(); };
$("#settingsBtn").onclick = () => settingsDialog.show();
if (window.innerWidth > 860) document.body.classList.add("side-open");

settingsDialog.load();
refreshSessions();
poll();
el.input.focus();
