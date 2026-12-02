"use strict";
/* Water Products Assistant - chat client (no build step, no external dependencies) */
const $ = (s) => document.querySelector(s);
const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} },
};

const SUGGESTIONS = [
  ["Customer", "I want to buy a pump for a borehole at my home. What should I check before choosing one?"],
  ["Customer", "What is the difference between a submersible pump and a surface pump?"],
  ["Engineer", "What is the width of the Dayliff DG12000DSM?"],
  ["Engineer", "My pump keeps tripping on overload. What should I check?"],
];

let convs = store.get("wa.convs", []);
let currentId = store.get("wa.current", null);
let token = store.get("wa.token", "");
let busy = false, abortCtl = null, info = null;

/* ------------------------------------------------------------ markdown (escaped first; small subset) */
const esc = (s) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const inline = (s) => esc(s).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
  .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
function md(text) {
  const lines = text.replace(/\r/g, "").split("\n");
  let out = "", i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (!l.trim()) { i++; continue; }
    if (/^\s*\|/.test(l)) {                                   // table
      const rows = [];
      while (i < lines.length && /^\s*\|/.test(lines[i])) { rows.push(lines[i]); i++; }
      const cells = (r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const body = rows.filter((r) => !/^\s*\|?[\s:|-]+\|?\s*$/.test(r) || !/-/.test(r));
      const sep = rows.length > 1 && /^\s*\|?[\s:|-]+\|?\s*$/.test(rows[1]) && /-/.test(rows[1]);
      let h = '<div class="tbl"><table>';
      body.forEach((r, k) => { const tag = sep && k === 0 ? "th" : "td"; h += "<tr>" + cells(r).map((c) => `<${tag}>${inline(c)}</${tag}>`).join("") + "</tr>"; });
      out += h + "</table></div>"; continue;
    }
    if (/^\s*[-*•]\s+/.test(l)) {                             // bullet list
      out += "<ul>"; while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) { out += "<li>" + inline(lines[i].replace(/^\s*[-*•]\s+/, "")) + "</li>"; i++; } out += "</ul>"; continue;
    }
    if (/^\s*\d+[.)]\s+/.test(l)) {                           // numbered list
      out += "<ol>"; while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) { out += "<li>" + inline(lines[i].replace(/^\s*\d+[.)]\s+/, "")) + "</li>"; i++; } out += "</ol>"; continue;
    }
    const para = [];                                          // paragraph
    while (i < lines.length && lines[i].trim() && !/^\s*(\||[-*•]\s|\d+[.)]\s)/.test(lines[i])) { para.push(lines[i]); i++; }
    out += "<p>" + para.map(inline).join("<br>") + "</p>";
  }
  return out;
}

/* ------------------------------------------------------------ state helpers */
const cur = () => convs.find((c) => c.id === currentId);
const save = () => { store.set("wa.convs", convs.slice(0, 60)); store.set("wa.current", currentId); };
const uid = () => Math.random().toString(36).slice(2) + Date.now().toString(36);
function newConv() {
  if (busy) return;
  const e = convs.find((c) => !c.messages.length);
  if (e) { currentId = e.id; } else { const c = { id: uid(), title: "New chat", messages: [], updated: Date.now() }; convs.unshift(c); currentId = c.id; }
  save(); render(); $("#input").focus(); closeSidebar();
}

/* ------------------------------------------------------------ rendering */
function renderSidebar() {
  const list = $("#convList"); list.innerHTML = "";
  const now = Date.now(), day = 864e5, groups = { Today: [], Yesterday: [], Earlier: [] };
  convs.slice().sort((a, b) => b.updated - a.updated).forEach((c) => {
    const age = now - c.updated; (age < day ? groups.Today : age < 2 * day ? groups.Yesterday : groups.Earlier).push(c);
  });
  for (const [name, items] of Object.entries(groups)) {
    if (!items.length) continue;
    list.append(el("div", "group", name));
    items.forEach((c) => {
      const d = el("div", "conv" + (c.id === currentId ? " active" : ""));
      d.append(el("span", "", esc(c.title)));
      const x = el("button", "", "✕"); x.title = "Delete"; x.setAttribute("aria-label", "Delete conversation");
      x.onclick = (ev) => { ev.stopPropagation(); if (busy) return; convs = convs.filter((k) => k.id !== c.id); if (currentId === c.id) currentId = convs[0]?.id || null; if (!currentId) { newConv(); return; } save(); render(); };
      d.append(x); d.onclick = () => { if (busy) return; currentId = c.id; save(); render(); closeSidebar(); };
      list.append(d);
    });
  }
}

function botRow(m, idx) {
  const row = el("div", "row bot"); row.dataset.idx = idx;
  row.append(el("div", "avatar", "💧"));
  const b = el("div", "bubble"); const c = el("div", "content", md(m.content)); b.append(c);
  const act = el("div", "actions");
  const mk = (label, title, fn, cls) => { const x = el("button", cls || "", label); x.title = title; x.setAttribute("aria-label", title); x.onclick = fn; act.append(x); return x; };
  mk("⧉ Copy", "Copy answer", (e) => { navigator.clipboard?.writeText(m.content); e.target.textContent = "✓ Copied"; setTimeout(() => (e.target.textContent = "⧉ Copy"), 1200); });
  if (idx === cur().messages.length - 1) mk("↻ Retry", "Regenerate answer", () => regenerate());
  mk("👍", "Good answer", () => rate(idx, "up"), m.rating === "up" ? "on" : "");
  mk("👎", "Wrong or unhelpful", () => rate(idx, "down"), m.rating === "down" ? "on" : "");
  if (m.seconds) act.append(el("span", "meta", `${m.seconds}s`));
  b.append(act); row.append(b); return row;
}
function render() {
  renderSidebar();
  const c = cur(), box = $("#messages");
  $("#chatTitle").textContent = c?.title || "New chat";
  [...box.querySelectorAll(".row")].forEach((n) => n.remove());
  const empty = $("#empty"); empty.hidden = !!c?.messages.length;
  (c?.messages || []).forEach((m, i) => {
    if (m.role === "user") { const r = el("div", "row user"); r.append(el("div", "bubble", esc(m.content))); box.append(r); }
    else box.append(botRow(m, i));
  });
  scrollDown(true);
}
function scrollDown(force) { const b = $("#messages"); if (force || b.scrollHeight - b.scrollTop - b.clientHeight < 160) b.scrollTop = b.scrollHeight; }

/* ------------------------------------------------------------ chat */
function authHeaders() { return token ? { "X-Access-Token": token } : {}; }
async function ask(c) {
  // the server adds the system prompt; we only send the real turns
  const turns = c.messages.filter((m) => !m.error).map(({ role, content }) => ({ role, content }));
  busy = true; setBusy(true);
  const box = $("#messages");
  const row = el("div", "row bot"); row.append(el("div", "avatar", "💧"));
  const bub = el("div", "bubble"); const content = el("div", "content", '<span class="typing"><i></i><i></i><i></i></span>');
  bub.append(content); row.append(bub); box.append(row); scrollDown(true);

  let text = "", started = false, finished = false, seconds = 0, pending = null;
  const paint = () => { pending = null; content.innerHTML = md(text) + (finished ? "" : '<span class="typing"><i></i><i></i><i></i></span>'); scrollDown(); };
  abortCtl = new AbortController();
  try {
    const res = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json", ...authHeaders() },
      body: JSON.stringify({ messages: turns }), signal: abortCtl.signal });
    if (res.status === 401) { await login(true); throw new Error("Access code required"); }
    if (!res.ok) { let d = res.statusText; try { d = (await res.json()).detail || d; } catch {} throw new Error(d); }
    const reader = res.body.getReader(), dec = new TextDecoder(); let buf = "";
    for (;;) {
      const { value, done } = await reader.read(); if (done) break;
      buf += dec.decode(value, { stream: true });
      let k; while ((k = buf.indexOf("\n\n")) >= 0) {
        const line = buf.slice(0, k).trim(); buf = buf.slice(k + 2);
        if (!line.startsWith("data:")) continue;
        const ev = JSON.parse(line.slice(5));
        if (ev.type === "queued") content.innerHTML = `<span class="queued">Waiting for the assistant… (${ev.ahead} ahead of you)</span>`;
        else if (ev.type === "token") { started = true; text += ev.text; if (!pending) pending = requestAnimationFrame(paint); }
        else if (ev.type === "replace") { text = ev.text; if (!pending) pending = requestAnimationFrame(paint); }
        else if (ev.type === "done") { seconds = ev.seconds; }
        else if (ev.type === "error") throw new Error(ev.message);
      }
    }
    finished = true; paint();
    if (text.trim()) c.messages.push({ role: "assistant", content: text.trim(), seconds });
    else c.messages.push({ role: "assistant", content: "(no answer was generated)", error: true });
  } catch (err) {
    finished = true;
    if (err.name === "AbortError") { if (text.trim()) c.messages.push({ role: "assistant", content: text.trim() + " …", stopped: true }); }
    else { c.messages.push({ role: "assistant", content: "⚠ " + err.message, error: true }); }
  } finally {
    busy = false; abortCtl = null; setBusy(false); c.updated = Date.now(); save(); render();
  }
}

async function send(text) {
  text = (text ?? $("#input").value).trim();
  if (!text || busy) return;
  const c = cur() || (newConv(), cur());
  c.messages = c.messages.filter((m) => !m.error);       // drop failed attempts so roles keep alternating
  if (c.messages.length && c.messages[c.messages.length - 1].role === "user") c.messages.pop();
  c.messages.push({ role: "user", content: text });
  if (c.title === "New chat") c.title = text.length > 48 ? text.slice(0, 46) + "…" : text;
  $("#input").value = ""; autosize(); save(); render(); await ask(c);
}
async function regenerate() {
  const c = cur(); if (busy || !c) return;
  while (c.messages.length && c.messages[c.messages.length - 1].role === "assistant") c.messages.pop();
  if (!c.messages.length) return; render(); await ask(c);
}

/* ------------------------------------------------------------ feedback
   Public users: 👍 / 👎 only (👎 is recorded as 'unsatisfied', optional fixed reason). No free text is ever sent.
   Reviewers (signed in with the reviewer code): can also type the expected answer. Nothing becomes training data until reviewed. */
let rtoken = sessionStorage.getItem("wa.rtoken") || "";
const rHeaders = () => (rtoken ? { "X-Reviewer-Token": rtoken } : {});
const REASONS = [["wrong", "Incorrect information"], ["not_helpful", "Not helpful"], ["unclear", "Unclear"], ["other", "Other"]];

async function rate(idx, rating) {
  const c = cur(), m = c.messages[idx]; if (!m || m.error || m.rating === rating) return;
  m.rating = rating; save();
  let fid = null;
  try {
    const r = await fetch("/api/feedback", { method: "POST", headers: { "Content-Type": "application/json", ...authHeaders() },
      body: JSON.stringify({ rating, conversation_id: c.id, messages: c.messages.slice(0, idx + 1).map(({ role, content }) => ({ role, content })) }) });
    if (r.ok) fid = (await r.json()).id;
  } catch {}
  m.fid = fid; save(); render();
  if (rating !== "down" || !fid) return;
  const bub = document.querySelector(`.row.bot[data-idx="${idx}"] .bubble`); if (!bub) return;
  const box = el("div", "fixbox");
  if (rtoken) {                                                    // reviewer mode: expected answer
    box.innerHTML = '<small>Reviewer: what should the answer have been?</small><textarea placeholder="Expected answer"></textarea><div class="btns"><button class="btn" data-a="skip">Skip</button><button class="btn primary" data-a="send">Save expected answer</button></div>';
    box.querySelector('[data-a="skip"]').onclick = () => box.remove();
    box.querySelector('[data-a="send"]').onclick = async () => {
      const v = box.querySelector("textarea").value.trim(); if (!v) return;
      const ok = await reviewCall(fid, "correct", v);
      box.innerHTML = `<small>${ok ? "Saved for review." : "Could not save - are you still signed in as a reviewer?"}</small>`; if (ok) setTimeout(() => box.remove(), 1500);
    };
  } else {                                                         // production: unsatisfied + fixed reasons only
    box.innerHTML = '<small>Marked as unsatisfied. Thank you - this will be reviewed. What was wrong?</small><div class="btns reasons"></div>';
    const holder = box.querySelector(".reasons");
    REASONS.forEach(([k, label]) => {
      const b = el("button", "btn", esc(label)); b.type = "button";
      b.onclick = async () => { await fetch(`/api/feedback/${fid}/reason`, { method: "POST", headers: { "Content-Type": "application/json", ...authHeaders() }, body: JSON.stringify({ reason: k }) }).catch(() => {}); box.innerHTML = "<small>Thanks - noted.</small>"; setTimeout(() => box.remove(), 1500); };
      holder.append(b);
    });
  }
  bub.append(box);
}

async function reviewCall(id, action, correction) {
  try {
    const r = await fetch(`/api/review/${id}`, { method: "POST", headers: { "Content-Type": "application/json", ...rHeaders() }, body: JSON.stringify({ action, correction }) });
    if (r.status === 401) { leaveReviewer(); return false; }
    return r.ok;
  } catch { return false; }
}

/* ---- reviewer mode ---- */
function reviewerUI() {
  const on = !!rtoken, avail = !!(info && info.review_available);
  $("#modeBadge").hidden = !on; $("#queueBtn").hidden = !on; $("#reviewBtn").hidden = on || !avail;
}
function leaveReviewer() { rtoken = ""; sessionStorage.removeItem("wa.rtoken"); $("#queue").hidden = true; reviewerUI(); render(); }
async function reviewerLogin() {
  const dlg = $("#reviewerDlg"); $("#rtokenInput").value = ""; $("#rloginErr").hidden = true; dlg.showModal();
  await new Promise((res) => dlg.addEventListener("close", res, { once: true }));
  if (dlg.returnValue !== "ok") return;
  const t = $("#rtokenInput").value.trim(); if (!t) return;
  const r = await fetch("/api/review/session", { headers: { "X-Reviewer-Token": t } }).catch(() => null);
  if (r && r.ok) { rtoken = t; sessionStorage.setItem("wa.rtoken", t); reviewerUI(); render(); }
  else { $("#rloginErr").hidden = false; dlg.showModal(); await new Promise((res) => dlg.addEventListener("close", res, { once: true })); }
}

const QTABS = [["unsatisfied", "Unsatisfied"], ["satisfied", "Satisfied"], ["conversations", "Logged conversations"], ["reviewed", "Reviewed"]];
let qFilter = "unsatisfied";
async function openQueue() {
  $("#queue").hidden = false;
  const tabs = $("#qTabs"); tabs.innerHTML = "";
  QTABS.forEach(([k, label]) => { const b = el("button", k === qFilter ? "on" : "", esc(label)); b.onclick = () => { qFilter = k; openQueue(); }; tabs.append(b); });
  const list = $("#qList"); list.innerHTML = '<div class="qempty">Loading…</div>';
  const r = await fetch(`/api/review/items?filter=${qFilter}`, { headers: rHeaders() }).catch(() => null);
  if (!r || r.status === 401) { leaveReviewer(); return; }
  if (!r.ok) { list.innerHTML = '<div class="qempty">Could not load the queue.</div>'; return; }
  const { items, total } = await r.json(); list.innerHTML = "";
  if (!items.length) { list.innerHTML = '<div class="qempty">Nothing here.</div>'; return; }
  if (total > items.length) list.append(el("div", "q-note", `Showing ${items.length} of ${total}.`));
  items.forEach((it) => list.append(queueCard(it)));
}
function queueCard(it) {
  const d = el("div", "qitem"), msgs = it.messages, a = msgs[msgs.length - 1].content, q = msgs[msgs.length - 2]?.content || "";
  const when = new Date(it.ts * 1000).toLocaleString();
  const status = it.rating === "down" ? "unsatisfied" + (it.reason ? ` (${esc(it.reason)})` : "") : it.rating === "up" ? "satisfied" : "logged conversation";
  d.innerHTML = `<div class="qmeta">${esc(when)} · model ${esc(it.model || "?")} · ${status}${it.state !== "pending" ? `<span class="qtag ${it.state}">${it.state}</span>` : ""}</div>` +
    (msgs.length > 2 ? `<details><summary>Earlier turns (${msgs.length - 2})</summary>${msgs.slice(0, -2).map((m) => `<div class="qq"><b>${m.role === "user" ? "User" : "Assistant"}:</b> ${esc(m.content)}</div>`).join("")}</details>` : "") +
    `<div class="qq"><b>User:</b> ${esc(q)}</div><div class="qa"><b>Model answer</b><div class="content">${md(a)}</div></div>` +
    `<textarea placeholder="Expected (correct) answer - required to save a correction">${esc(it.review?.correction || "")}</textarea>` +
    '<div class="btns"><button class="btn primary" data-a="correct">Save correction</button><button class="btn" data-a="approve">Answer is correct</button><button class="btn" data-a="dismiss">Dismiss</button></div>';
  d.querySelectorAll("button[data-a]").forEach((b) => b.onclick = async () => {
    const action = b.dataset.a, v = d.querySelector("textarea").value.trim();
    if (action === "correct" && !v) { d.querySelector("textarea").focus(); return; }
    b.disabled = true; const ok = await reviewCall(it.id, action, v); if (ok) d.remove(); else b.disabled = false;
  });
  return d;
}

/* ------------------------------------------------------------ UI plumbing */
function setBusy(b) { $("#sendBtn").hidden = b; $("#stopBtn").hidden = !b; $("#input").disabled = false; }
function autosize() { const t = $("#input"); t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight, 180) + "px"; }
function closeSidebar() { $("#sidebar").classList.remove("open"); $("#scrim").hidden = true; }
function setTheme(t) { if (t) document.documentElement.dataset.theme = t; else delete document.documentElement.dataset.theme; }

async function login(force) {
  const dlg = $("#loginDlg");
  for (;;) {
    if (!force && token) { const r = await fetch("/api/session", { headers: authHeaders() }); if (r.ok) return true; }
    force = false; $("#loginErr").hidden = !token; token = "";
    $("#tokenInput").value = ""; if (!dlg.open) dlg.showModal();
    await new Promise((res) => dlg.addEventListener("close", res, { once: true }));
    token = $("#tokenInput").value.trim(); store.set("wa.token", token);
    const r = await fetch("/api/session", { headers: authHeaders() }); if (r.ok) return true;
  }
}

async function refreshInfo() {
  try {
    info = await (await fetch("/api/info")).json();
    const s = $("#status"), t = $("#statusText"), banner = $("#banner");
    s.className = "status " + (info.status === "ready" ? "ok" : info.status === "loading" ? "" : "bad");
    reviewerUI();
    t.textContent = info.status === "ready" ? `online · model ${info.version}` : info.status === "loading" ? "loading the model…" : "offline";
    banner.hidden = info.status === "ready" || info.status === "loading";
    if (!banner.hidden) banner.textContent = info.error || "The model is not available right now.";
    return info;
  } catch { $("#status").className = "status bad"; $("#statusText").textContent = "cannot reach server"; }
}

function init() {
  setTheme(store.get("wa.theme", null));
  const chips = $("#chips");
  SUGGESTIONS.forEach(([who, q]) => { const b = el("button", "chip", `<small>${who}</small>${esc(q)}`); b.type = "button"; b.onclick = () => send(q); chips.append(b); });
  $("#composer").addEventListener("submit", (e) => { e.preventDefault(); send(); });
  $("#input").addEventListener("input", autosize);
  $("#input").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); } });
  $("#stopBtn").onclick = () => abortCtl?.abort();
  $("#newChat").onclick = newConv;
  $("#reviewBtn").onclick = reviewerLogin; $("#queueBtn").onclick = openQueue;
  $("#qClose").onclick = () => ($("#queue").hidden = true); $("#qExit").onclick = leaveReviewer;
  $("#menuBtn").onclick = () => { $("#sidebar").classList.add("open"); $("#scrim").hidden = false; };
  $("#scrim").onclick = closeSidebar;
  $("#themeBtn").onclick = () => { const dark = matchMedia("(prefers-color-scheme: dark)").matches; const now = document.documentElement.dataset.theme || (dark ? "dark" : "light"); const nx = now === "dark" ? "light" : "dark"; store.set("wa.theme", nx); setTheme(nx); };
  $("#clearBtn").onclick = () => { if (busy || !confirm("Delete all conversations on this device?")) return; convs = []; currentId = null; newConv(); };
  document.addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); newConv(); } });
  if (!convs.length || !cur()) { currentId = convs[0]?.id || null; if (!currentId) { const c = { id: uid(), title: "New chat", messages: [], updated: Date.now() }; convs = [c]; currentId = c.id; } }
  render();
  refreshInfo().then(async (i) => { if (i?.auth_required) await login(false); });
  setInterval(refreshInfo, 15000);
}
init();
