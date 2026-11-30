"use strict";
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// ---- which page: /student is the home page, /course/<id> is one course ---------------------------------
// Returns null for the home page, the course id (a positive number) for a course page, and 0 for a bad id.
function courseIdFromPath(pathname) {
  const m = /^\/course\/([^/]*)\/?$/.exec(pathname);
  if (!m) return null;
  return /^[0-9]+$/.test(m[1]) && Number(m[1]) > 0 ? Number(m[1]) : 0;
}
const byCourse = (items, id) => (items || []).filter((x) => x.course_id === id);
const filterPolls = (polls, id) => ({ open: byCourse(polls.open, id), closed: byCourse(polls.closed, id) });
const filterLectures = (groups, id) => (groups || []).filter((g) => g.course_id === id);
// The spot checks of the course page being shown; none on the home page.
const visibleChecks = (checks, id) => (id ? byCourse(checks, id) : []);
const COURSE = courseIdFromPath(location.pathname);

let es = null;
let state = null;
const tried = new Set();         // spot checks we already tried to answer by location
const notes = {};                // spot check id -> message to show
const modeNotes = {};            // session id -> message about the in class / online choice
let tick = null;

// FastAPI sends detail as a string, or as a list of {msg} objects for a 422.
function detailOf(r, fallback) {
  const d = r.body && r.body.detail;
  if (Array.isArray(d)) return d.map((e) => (e && e.msg) || "invalid value").join("; ");
  return (typeof d === "string" && d) || fallback;
}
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
  const enrolled = COURSE !== null && state.courses.some((c) => c.id === COURSE);
  $("home").classList.toggle("hidden", COURSE !== null);
  $("notenrolled").classList.toggle("hidden", COURSE === null || enrolled);
  $("coursepage").classList.toggle("hidden", !enrolled);
  if (COURSE === null) { renderHome(); document.title = "Smart Classroom - Student"; return; }
  if (!enrolled) return;
  $("coursetitle").textContent = courseName(COURSE);
  document.title = `${courseName(COURSE)} - Smart Classroom`;
  renderChecks();
  renderPolls();
  renderLectures();
  renderHomework();
  renderHistory();
  locationExplainer();
}

function renderHome() {
  $("courselist").innerHTML = state.courses.length
    ? state.courses.map((c) => `<div style="margin-bottom:10px"><a class="btn" href="/course/${c.id}">${esc(c.name)}</a>${c.session_open ? ` <span class="badge">open now</span>` : ""}</div>`).join("")
    : "You are not on any course yet.";
}

function renderPopups() {
  $("popups").innerHTML = state.popups.map((p) => `<div class="banner">${esc(p.text)}</div>`).join("");
}

function courseName(id) { const c = state.courses.find((c) => c.id === id); return c ? c.name : ""; }

function checkHtml(c) {
  if (c.answered) {
    const how = c.answered === "location" ? "automatically, by your location" : "with a tap";
    return `<div class="note ok">Checked in ${how}. Thank you.</div>`;
  }
  const msg = notes[c.id] ? `<div class="note warn">${esc(notes[c.id])}</div>` : "";
  return `<div class="check" data-id="${c.id}" data-left="${c.seconds_left}">
    <div class="muted">${esc(courseName(c.course_id))} - spot check</div>
    <div class="count"><span class="secs">${c.seconds_left}</span> s</div>
    ${msg}
    <button class="primary big" onclick="tap(${c.id})">I'm here</button>
    ${c.has_point && navigator.geolocation ? `<button class="big" style="margin-top:8px" onclick="useLocation(${c.id})">Use my location</button>` : ""}</div>`;
}

// Only a real web address becomes a link; anything else (a meeting code) is plain text.
function linkHtml(url) {
  if (!url) return `<div class="note warn">Your lecturer has not added a meeting link yet.</div>`;
  if (/^https?:\/\//i.test(url)) return `<div class="note"><a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(url)}</a></div>`;
  return `<div class="note">${esc(url)}</div>`;
}

function sessionHtml(s) {
  const name = `<b>${esc(s.course)}</b>`;
  if (s.mode === null || s.mode === undefined) {
    const msg = modeNotes[s.session_id] ? `<div class="note warn">${esc(modeNotes[s.session_id])}</div>` : "";
    return `<div class="session" style="margin-bottom:14px">${name}<div class="muted">Where are you today?</div>${msg}
      <button class="primary big" onclick="chooseMode(${s.session_id}, 'in_class')">I'm in class</button>
      <button class="big" style="margin-top:8px" onclick="chooseMode(${s.session_id}, 'online')">I'm online</button></div>`;
  }
  if (s.mode === "online") {
    return `<div class="session" style="margin-bottom:14px">${name}<div class="note ok">You joined online.</div>${linkHtml(s.online_url)}</div>`;
  }
  const mine = byCourse(state.checks, s.course_id);
  const body = mine.length ? mine.map(checkHtml).join("") : `<div class="muted">You are in class. Spot checks appear here.</div>`;
  const n = Number(s.answered) || 0;
  const count = `<div class="muted">${esc(`You have answered ${n} check${n === 1 ? "" : "s"} so far.`)}</div>`;
  return `<div class="session" style="margin-bottom:14px">${name}${count}${body}</div>`;
}

function renderChecks() {
  const sessions = byCourse(state.sessions, COURSE);
  $("sessions").textContent = sessions.length ? "" : "No session is open right now.";
  $("checks").innerHTML = sessions.map(sessionHtml).join("");
  startCountdown();
}

async function chooseMode(sessionId, mode) {
  const r = await api(`/api/sessions/${sessionId}/mode`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mode }) });
  if (!r.ok || !r.body) modeNotes[sessionId] = "Could not send. Try again.";
  else if (r.body.result === "rejected") {
    if (r.body.reason === "already_chosen") delete modeNotes[sessionId];
    else modeNotes[sessionId] = r.body.reason === "session_closed" ? "This session is closed." : "Could not save your choice.";
  } else delete modeNotes[sessionId];
  refresh();
}
window.chooseMode = chooseMode;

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
  if (r.body.result === "rejected") {
    notes[id] = r.body.reason === "choose_first" ? "Choose In class or Online first."
      : r.body.reason === "online_student" ? "You joined online, so there is nothing to tap." : "This check is closed.";
  }
  refresh();
}
window.tap = tap;

// Location answer (FR-4.7 to FR-4.9). The position is sent once and never stored.
// It runs by itself when a check appears, and again from the "Use my location" button: iPhones prompt most
// reliably after a tap, and a student who dismissed the prompt can try again without reloading the page.
const IPHONE_HELP = "On an iPhone: Settings > Privacy & Security > Location Services > Safari Websites > While Using the App, "
  + "and in Safari tap the aA button > Website Settings > Location > Allow. Then press the location button again.";

// The most accurate fix within about 12 seconds: a phone first reports a coarse Wi-Fi or cell position (often
// 50 to 100 m off) and refines it with GPS. Stop early once the fix is within 25 m. Rejects with the last error.
function bestPosition() {
  return new Promise((resolve, reject) => {
    let best = null, lastErr = null, done = false, watch = null, timer = null;
    const finish = () => {
      if (done) return; done = true;
      if (watch !== null) navigator.geolocation.clearWatch(watch);
      clearTimeout(timer);
      if (best) resolve(best); else reject(lastErr || { code: 3 });
    };
    watch = navigator.geolocation.watchPosition((p) => {
      if (!best || p.coords.accuracy < best.coords.accuracy) best = p;
      if (p.coords.accuracy <= 25) finish();
    }, (e) => { lastErr = e; if (e.code === 1) finish(); }, { enableHighAccuracy: true, maximumAge: 0, timeout: 20000 });
    timer = setTimeout(finish, 12000);
  });
}

async function locate(c) {
  if (!window.isSecureContext) {
    notes[c.id] = "Your phone only shares its location on a secure (https) page. Open the https link from your lecturer, or tap the button.";
    renderChecks(); return;
  }
  notes[c.id] = "Checking your location...";
  renderChecks();
  let pos;
  try {
    pos = await bestPosition();
  } catch (e) {
    notes[c.id] = e.code === 1
      ? "Location is blocked for this page, so please tap the button. " + IPHONE_HELP
      : "Your phone could not find your location (try near a window), so please tap the button.";
    renderChecks(); return;
  }
  const r = await api(`/api/spot-checks/${c.id}/respond`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ lat: pos.coords.latitude, lng: pos.coords.longitude }),
  });
  const b = r.body || {};
  if (b.result === "outside") {
    notes[c.id] = b.distance_m !== undefined
      ? `You seem to be about ${b.distance_m} m from the classroom point (the limit is ${b.radius_m} m; your phone's accuracy is about ${Math.round(pos.coords.accuracy)} m). If you are in the room, tell your lecturer or tap the button.`
      : "You do not seem to be in the classroom. If you are online, tap the button.";
  } else if (b.result === "rejected") notes[c.id] = "This check is closed.";
  else delete notes[c.id];
  refresh();
}

function autoAnswer() {
  for (const c of visibleChecks(state.checks, COURSE)) {
    if (c.answered || tried.has(c.id)) continue;
    tried.add(c.id);
    if (!c.has_point || !navigator.geolocation) continue;
    locate(c);
  }
}
window.useLocation = (id) => { const c = state && state.checks.find((x) => x.id === id); if (c) locate(c); };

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
  const polls = filterPolls(state.polls, COURSE);
  const open = polls.open[0];
  if (open) {
    box.innerHTML = `<b>${esc(open.question)}</b>` + open.options.map((o) =>
      `<button class="opt ${open.my_vote === o.id ? "mine" : ""}" ${open.my_vote ? "disabled" : ""} onclick="vote(${open.id},${o.id})">${esc(o.text)}</button>`).join("")
      + (open.my_vote ? `<div class="note ok">Your vote is in.</div>` : "");
    return;
  }
  const closed = polls.closed[0];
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

$("csend").onclick = async () => {
  const text = $("ctext").value.trim();
  if (!text) { $("cmsg").textContent = "Write something first."; return; }
  const r = await api("/api/comments", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ course_id: COURSE, text }) });
  $("cmsg").textContent = r.ok ? "Sent to the lecturer." : detailOf(r, "Could not send.");
  if (r.ok) $("ctext").value = "";
};

function renderLectures() {
  const parts = [];
  for (const group of filterLectures(state.lectures, COURSE)) {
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
  const homework = byCourse(state.homework, COURSE);
  if (!homework.length) { $("homework").textContent = "No assignments yet."; return; }
  const key = JSON.stringify(homework);
  if (key === renderHomework.last) return;      // nothing changed: do not wipe a form the student is filling in
  const busy = document.activeElement && document.activeElement.closest && document.activeElement.closest("#homework form");
  if (busy) return;
  renderHomework.last = key;
  const when = (t) => esc(String(t || "").replace("T", " ").slice(0, 16));
  $("homework").innerHTML = homework.map((a) => {
    const subs = a.submissions.map((s) => {
      let status = `<span class="muted">being checked...</span>`;
      if (s.status === "done") status = `<pre class="text">${esc(s.review)}</pre>`;
      else if (s.status === "failed") status = `<div class="note bad">The check failed. Try uploading again.</div>`;
      return `<div class="note ${s.status === "done" ? "ok" : ""}"><b>Version ${s.version}</b> <span class="muted">${when(s.created_at)}</span>
        <a href="/api/submissions/${s.id}/file">Download your PDF</a><div>${status}</div></div>`;
    }).join("");
    let grade = "";
    if (a.grade) {
      const g = a.grade;
      const marker = g.version !== g.latest_version ? ` for version ${g.version} (your latest is version ${g.latest_version})` : "";
      grade = `<div class="note ok"><b>Graded: ${esc(g.grade)}/100</b>${esc(marker)}${g.comment ? `<div>${esc(g.comment)}</div>` : ""}</div>`;
    }
    const deadline = a.deadline ? `<div class="muted">Deadline: ${when(a.deadline)}${a.closed ? " Closed" : ""}</div>` : "";
    const questions = a.has_questions ? `<div><a class="btn" href="/api/assignments/${a.id}/questions">Download the questions (PDF)</a></div>` : "";
    const used = a.max_versions ? `<div class="muted">${a.versions_used} of ${a.max_versions} versions used</div>` : "";
    const form = a.can_upload
      ? `<form onsubmit="return submitHw(event, ${a.id})">
        <label>Your solution (PDF)</label><input type="file" name="file" accept="application/pdf" required>
        <div style="margin-top:8px"><button class="primary">Upload for review</button> <span class="muted msg"></span></div>
      </form>`
      : `<div class="note warn">${a.block === "deadline_passed" ? "The deadline has passed." : `You used all ${esc(a.max_versions)} versions.`}</div>`;
    return `<div style="margin-bottom:16px"><b>${esc(a.title)}</b> <span class="muted">${esc(courseName(a.course_id))}</span>
      ${deadline}${questions}${used}
      <div class="note">An AI compares your work with your classmates' work. Names are never shown or sent.</div>
      ${form}${subs}${grade}</div>`;
  }).join("");
}

async function submitHw(ev, id) {
  ev.preventDefault();
  const form = ev.target;
  const msg = form.querySelector(".msg");
  const fd = new FormData(form);
  msg.textContent = "Uploading...";
  const r = await api(`/api/assignments/${id}/submit`, { method: "POST", body: fd });
  msg.textContent = r.ok ? "Uploaded. The review will appear here." : detailOf(r, "Upload failed.");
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
  const history = byCourse(state.history, COURSE);
  if (!history.length) { $("history").textContent = "Nothing yet."; return; }
  $("history").innerHTML = `<table><tr><th>Course</th><th>Date</th><th>Checks</th><th>Status</th></tr>` +
    history.map((h) => `<tr><td>${esc(h.course)}</td><td>${esc(h.start.replace("T", " ").slice(0, 16))}</td><td>${h.answered}/${h.total}</td><td>${esc(h.status)}</td></tr>`).join("") + `</table>`;
}

$("regform").onsubmit = async (ev) => {
  ev.preventDefault();
  const r = await api("/api/register", { method: "POST", body: new FormData(ev.target) });
  $("regmsg").innerHTML = r.ok ? "" : `<div class="note bad">${esc(detailOf(r, "Could not register."))}</div>`;
  if (r.ok) { await refresh(); connect(); }
};

refresh().then(() => { if (state) connect(); });
