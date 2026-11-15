"use strict";
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let es = null;
let state = null;
const tried = new Set();         // spot checks we already tried to answer by location
const notes = {};                // spot check id -> message to show
let tick = null;

async function api(path, opts) {
  const r = await fetch(path, { credentials: "same-origin", ...opts });
  let body = null;
  try { body = await r.json(); } catch (e) { /* not json */ }
  return { ok: r.ok, status: r.status, body };
}

async function refresh() {
  const r = await api("/api/state");
  if (r.status === 401) { showRegister(); return; }
  if (!r.ok) return;
  state = r.body;
  $("register").classList.add("hidden");
  $("app").classList.remove("hidden");
  render();
  autoAnswer();
}

function showRegister() {
  $("app").classList.add("hidden");
  $("register").classList.remove("hidden");
  if (es) { es.close(); es = null; setLive(false); }
}

function setLive(on) { $("live").classList.toggle("on", on); }

function connect() {
  if (es && es.readyState !== 2) return;       // 2 = CLOSED
  es = new EventSource("/api/events");
  es.onopen = () => setLive(true);
  es.onerror = () => setLive(false);           // the browser reconnects by itself
  for (const name of ["hello", "state", "spot_check_open", "poll_open", "poll_closed", "popup", "popup_dismiss"]) {
    es.addEventListener(name, () => refresh());
  }
}

// A phone that slept or lost the network: reconnect and re-read everything.
function wake() { if (state) { connect(); refresh(); } }
document.addEventListener("visibilitychange", () => { if (!document.hidden) wake(); });
window.addEventListener("online", wake);
window.addEventListener("focus", wake);
setInterval(() => { if (state && !document.hidden) refresh(); }, 20000);   // safety net

// ---- rendering ------------------------------------------------------------------
function render() {
  $("who").textContent = state.student.name;
  renderPopups();
  renderChecks();
  renderPolls();
  renderComment();
  renderLectures();
  renderHomework();
  renderHistory();
  locationExplainer();
}

function renderPopups() {
  $("popups").innerHTML = state.popups.map((p) => `<div class="banner">${esc(p.text)}</div>`).join("");
}

function courseName(id) { const c = state.courses.find((c) => c.id === id); return c ? c.name : ""; }

function renderChecks() {
  const open = state.courses.filter((c) => c.session_open).map((c) => c.name);
  $("sessions").textContent = open.length ? "Session open: " + open.join(", ") : "No session is open right now.";
  const html = state.checks.map((c) => {
    if (c.answered) {
      const how = c.answered === "location" ? "automatically, by your location" : "with a tap";
      return `<div class="note ok">Checked in ${how}. Thank you.</div>`;
    }
    const msg = notes[c.id] ? `<div class="note warn">${esc(notes[c.id])}</div>` : "";
    return `<div class="check" data-id="${c.id}" data-left="${c.seconds_left}">
      <div class="muted">${esc(courseName(c.course_id))} - spot check</div>
      <div class="count"><span class="secs">${c.seconds_left}</span> s</div>
      ${msg}
      <button class="primary big" onclick="tap(${c.id})">I'm here</button></div>`;
  }).join("");
  $("checks").innerHTML = html;
  startCountdown();
}

function startCountdown() {
  if (tick) clearInterval(tick);
  const started = Date.now();
  tick = setInterval(() => {
    document.querySelectorAll(".check").forEach((el) => {
      const left = Math.max(0, Number(el.dataset.left) - Math.floor((Date.now() - started) / 1000));
      const s = el.querySelector(".secs"); if (s) s.textContent = left;
    });
  }, 500);
}

async function tap(id) {
  const r = await api(`/api/spot-checks/${id}/respond`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
  if (!r.ok || !r.body) { notes[id] = "Could not send. Try again."; renderChecks(); return; }
  if (r.body.result === "rejected") notes[id] = "This check is closed.";
  refresh();
}
window.tap = tap;

// Location auto-answer (FR-4.7 to FR-4.9). The position is sent once and never stored.
function autoAnswer() {
  for (const c of state.checks) {
    if (c.answered || tried.has(c.id)) continue;
    tried.add(c.id);
    if (!c.has_point || !navigator.geolocation) continue;
    notes[c.id] = "Checking your location...";
    renderChecks();
    navigator.geolocation.getCurrentPosition(async (pos) => {
      const r = await api(`/api/spot-checks/${c.id}/respond`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lat: pos.coords.latitude, lng: pos.coords.longitude }),
      });
      if (r.body && r.body.result === "outside") notes[c.id] = "You do not seem to be in the classroom. If you are online, tap the button.";
      else delete notes[c.id];
      refresh();
    }, () => {
      notes[c.id] = "Location is off, so please tap the button.";
      renderChecks();
    }, { enableHighAccuracy: true, timeout: 10000, maximumAge: 5000 });
  }
}

async function locationExplainer() {
  const box = $("locexplain");
  if (!navigator.permissions || !navigator.geolocation) { box.classList.add("hidden"); return; }
  try {
    const p = await navigator.permissions.query({ name: "geolocation" });
    box.classList.toggle("hidden", p.state !== "prompt");
  } catch (e) { box.classList.add("hidden"); }
}

$("allowloc").onclick = () => {
  navigator.geolocation.getCurrentPosition(() => locationExplainer(), () => locationExplainer(), { timeout: 10000 });
};

function renderPolls() {
  const box = $("pollbox");
  const open = state.polls.open[0];
  if (open) {
    box.innerHTML = `<b>${esc(open.question)}</b>` + open.options.map((o) =>
      `<button class="opt ${open.my_vote === o.id ? "mine" : ""}" ${open.my_vote ? "disabled" : ""} onclick="vote(${open.id},${o.id})">${esc(o.text)}</button>`).join("")
      + (open.my_vote ? `<div class="note ok">Your vote is in.</div>` : "");
    return;
  }
  const closed = state.polls.closed[0];
  if (!closed) { box.textContent = "Nothing open right now."; return; }
  const total = closed.options.reduce((a, o) => a + o.votes, 0) || 1;
  let verdict = "";
  if (closed.i_was_right === true) verdict = `<div class="note ok">You got it right.</div>`;
  if (closed.i_was_right === false) verdict = `<div class="note bad">Not this time.</div>`;
  box.innerHTML = `<b>${esc(closed.question)}</b> <span class="badge">closed</span>` + closed.options.map((o) =>
    `<div class="opt ${o.correct ? "right" : ""} ${closed.my_vote === o.id ? "mine" : ""}" style="padding:8px 12px;border:1px solid var(--line);border-radius:8px">
      ${esc(o.text)}${o.correct ? " (correct)" : ""} - ${o.votes}
      <div class="bar"><i style="width:${Math.round(100 * o.votes / total)}%"></i></div></div>`).join("") + verdict;
}

async function vote(pollId, optionId) {
  await api(`/api/polls/${pollId}/vote`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ option_id: optionId }) });
  refresh();
}
window.vote = vote;

function renderComment() {
  const sel = $("ccourse");
  const keep = sel.value;
  sel.innerHTML = state.courses.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("");
  if (keep) sel.value = keep;
}

$("csend").onclick = async () => {
  const text = $("ctext").value.trim();
  if (!text) { $("cmsg").textContent = "Write something first."; return; }
  const r = await api("/api/comments", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ course_id: Number($("ccourse").value), text }) });
  $("cmsg").textContent = r.ok ? "Sent to the lecturer." : (r.body && r.body.detail) || "Could not send.";
  if (r.ok) $("ctext").value = "";
};

function renderLectures() {
  const parts = [];
  for (const group of state.lectures) {
    for (const l of group.items) {
      let body = "";
      if (l.status === "done") {
        body = `<pre class="text">${esc(l.text)}</pre><a class="btn" href="/api/recordings/${l.summary_id}">Download the recording (MP4)</a>`;
      } else if (l.status === "failed") {
        body = `<div class="note warn">The summary is not available. You can still download the recording.</div><a class="btn" href="/api/recordings/${l.summary_id}">Download the recording (MP4)</a>`;
      } else {
        body = `<div class="note">The summary is being prepared...</div><a class="btn" href="/api/recordings/${l.summary_id}">Download the recording (MP4)</a>`;
      }
      parts.push(`<div style="margin-bottom:14px"><b>${esc(courseName(group.course_id))}</b> <span class="muted">${esc(l.start.replace("T", " "))}</span>${body}</div>`);
    }
  }
  $("lectures").innerHTML = parts.join("") || "No recordings yet.";
}

function renderHomework() {
  if (!state.homework.length) { $("homework").textContent = "No assignments yet."; return; }
  const key = JSON.stringify(state.homework);
  if (key === renderHomework.last) return;      // nothing changed: do not wipe a form the student is filling in
  const busy = document.activeElement && document.activeElement.closest && document.activeElement.closest("#homework form");
  if (busy) return;
  renderHomework.last = key;
  $("homework").innerHTML = state.homework.map((a) => {
    const subs = a.submissions.map((s) => {
      if (s.status === "done") return `<div class="note ok"><b>Review</b><pre class="text">${esc(s.review)}</pre></div>`;
      if (s.status === "failed") return `<div class="note bad">${esc(s.error)}</div>`;
      return `<div class="note">Your review is being prepared...</div>`;
    }).join("");
    return `<div style="margin-bottom:16px"><b>${esc(a.title)}</b> <span class="muted">${esc(courseName(a.course_id))}</span>
      <form onsubmit="return submitHw(event, ${a.id})">
        <label>Your solution (PDF)</label><input type="file" name="file" accept="application/pdf" required>
        <label style="display:flex;gap:8px;align-items:center;color:var(--text)"><input type="checkbox" name="add_to_dataset" value="true">
        Let my work be used (anonymously) as an example for other students' reviews</label>
        <div style="margin-top:8px"><button class="primary">Upload for review</button> <span class="muted msg"></span></div>
      </form>${subs}</div>`;
  }).join("");
}

async function submitHw(ev, id) {
  ev.preventDefault();
  const form = ev.target;
  const msg = form.querySelector(".msg");
  const fd = new FormData(form);
  if (!fd.get("add_to_dataset")) fd.set("add_to_dataset", "false");
  msg.textContent = "Uploading...";
  const r = await api(`/api/assignments/${id}/submit`, { method: "POST", body: fd });
  msg.textContent = r.ok ? "Uploaded. The review will appear here." : (r.body && r.body.detail) || "Upload failed.";
  if (r.ok) {
    form.reset();
    if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
    renderHomework.last = null;
    setTimeout(refresh, 300);
  }
  return false;
}
window.submitHw = submitHw;

function renderHistory() {
  if (!state.history.length) { $("history").textContent = "Nothing yet."; return; }
  $("history").innerHTML = `<table><tr><th>Course</th><th>Date</th><th>Checks</th><th>Status</th></tr>` +
    state.history.map((h) => `<tr><td>${esc(h.course)}</td><td>${esc(h.start.replace("T", " ").slice(0, 16))}</td><td>${h.answered}/${h.total}</td><td>${esc(h.status)}</td></tr>`).join("") + `</table>`;
}

$("regform").onsubmit = async (ev) => {
  ev.preventDefault();
  const r = await api("/api/register", { method: "POST", body: new FormData(ev.target) });
  $("regmsg").innerHTML = r.ok ? "" : `<div class="note bad">${esc((r.body && r.body.detail) || "Could not register.")}</div>`;
  if (r.ok) { await refresh(); connect(); }
};

refresh().then(() => { if (state) connect(); });
