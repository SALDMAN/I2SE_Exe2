"use strict";
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

let courses = [];
let courseId = null;
let tab = "setup";
let sessionId = null;
let sessions = [];
let lastHtml = {};

async function api(path, opts) {
  const r = await fetch(path, { credentials: "same-origin", ...opts });
  let body = null;
  try { body = await r.json(); } catch (e) { /* not json */ }
  return { ok: r.ok, status: r.status, body };
}
const post = (path, data) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data ?? {}) });

function say(text, kind) {
  $("msg").innerHTML = text ? `<div class="note ${kind || ""}">${esc(text)}</div>` : "";
  if (text) setTimeout(() => { if ($("msg").textContent === text) $("msg").innerHTML = ""; }, 6000);
}
function fail(r) { say((r.body && r.body.detail) || "Something went wrong.", "bad"); return false; }

// Only touch the DOM when the content changed, so typing in forms is never interrupted.
function setHtml(id, html) {
  if (lastHtml[id] === html) return;
  lastHtml[id] = html;
  $(id).innerHTML = html;
}

// After a successful upload the form is done: clear it and drop focus so the list can redraw.
function leaveForm(form) { form.reset(); if (document.activeElement && document.activeElement.blur) document.activeElement.blur(); }

// ---- tabs ----------------------------------------------------------------------
document.querySelectorAll("#tabs button").forEach((b) => b.onclick = () => showTab(b.dataset.tab));
function showTab(name) {
  tab = name;
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".tab").forEach((t) => {
    const on = t.id === "tab-" + name;
    t.classList.toggle("hidden", !on);
    t.style.display = on ? "grid" : "none";
  });
  refresh();
}

// ---- courses -----------------------------------------------------------------------
async function loadCourses(select) {
  const r = await api("/api/lecturer/courses");
  if (!r.ok) return;
  courses = r.body;
  if (select) courseId = select;
  if (!courseId && courses.length) courseId = courses[0].id;
  $("course").innerHTML = courses.map((c) => `<option value="${c.id}" ${c.id === courseId ? "selected" : ""}>${esc(c.name)}</option>`).join("");
}
$("course").onchange = () => { courseId = Number($("course").value); sessionId = null; refresh(); };

$("newcourse").onsubmit = async (ev) => {
  ev.preventDefault();
  const f = new FormData(ev.target);
  const r = await post("/api/lecturer/courses", { name: f.get("name"), m: +f.get("m"), n: +f.get("n"), window_seconds: +f.get("window_seconds") });
  if (!r.ok) return fail(r);
  ev.target.reset();
  await loadCourses(r.body.id);
  say("Course created.", "ok");
  refresh();
};

$("usemyloc").onclick = () => {
  if (!navigator.geolocation) { say("This browser cannot read the location.", "warn"); return; }
  navigator.geolocation.getCurrentPosition((p) => {
    const f = $("newlecture");
    f.lat.value = p.coords.latitude.toFixed(6);
    f.lng.value = p.coords.longitude.toFixed(6);
    say(`Location filled in (accuracy about ${Math.round(p.coords.accuracy)} m). Choose a radius.`, "ok");
  }, () => say("Could not read the location. Browsers need HTTPS (or localhost) and your permission.", "warn"),
  { enableHighAccuracy: true, timeout: 15000 });
};

$("newlecture").onsubmit = async (ev) => {
  ev.preventDefault();
  if (!courseId) return say("Create a course first.", "warn");
  const f = ev.target;
  const num = (v) => (v.trim() === "" ? null : Number(v));
  const r = await post(`/api/lecturer/courses/${courseId}/lectures`, {
    weekday: Number(f.weekday.value), start_time: f.start_time.value, end_time: f.end_time.value,
    lat: num(f.lat.value), lng: num(f.lng.value), radius_m: num(f.radius_m.value),
  });
  if (!r.ok) return fail(r);
  say("Lecture added.", "ok");
  await loadCourses(); refresh();
};

$("startnow").onclick = async () => {
  if (!courseId) return;
  const slot = $("nowslot").value;
  const r = await post(`/api/lecturer/courses/${courseId}/start-now`, { minutes: Number($("nowmin").value), slot_id: slot ? Number(slot) : null });
  if (!r.ok) return fail(r);
  sessionId = r.body.session_id;
  say("Session started.", "ok");
  await loadCourses(); showTab("live");
};

$("importform").onsubmit = async (ev) => {
  ev.preventDefault();
  if (!courseId) return say("Create a course first.", "warn");
  const r = await api(`/api/lecturer/courses/${courseId}/students`, { method: "POST", body: new FormData(ev.target) });
  if (!r.ok) return fail(r);
  ev.target.reset();
  say(`Imported ${r.body.imported} students.`, "ok");
  refresh();
};

async function renderSetup() {
  const c = courses.find((x) => x.id === courseId);
  if (!c) { setHtml("slots", "Pick or create a course first."); return; }
  setHtml("slots", c.slots.length ? `<table><tr><th>Day</th><th>Time</th><th>Classroom location</th></tr>` + c.slots.map((s) =>
    `<tr><td>${DAYS[s.weekday]}</td><td>${s.start_time}-${s.end_time}</td><td>${s.lat == null ? "none (everyone taps)" : `${s.lat.toFixed(5)}, ${s.lng.toFixed(5)}, radius ${s.radius_m} m`}</td></tr>`).join("") + `</table>`
    : "No lectures yet. Add one below.");
  $("nowslot").innerHTML = `<option value="">No location</option>` + c.slots.map((s) =>
    `<option value="${s.id}">${DAYS[s.weekday]} ${s.start_time}${s.lat == null ? "" : " (with location)"}</option>`).join("");
  const r = await api(`/api/lecturer/courses/${courseId}/students`);
  if (!r.ok) return;
  setHtml("students", r.body.length ? `<table><tr><th>Number</th><th>Name</th><th>Device</th><th>Attendance</th><th></th></tr>` + r.body.map((s) =>
    `<tr><td>${esc(s.student_number)}</td><td>${esc(s.name)}</td><td>${s.registered ? "registered" : "not yet"}</td>
     <td>${s.attendance_pct == null ? "-" : s.attendance_pct + "%"}</td>
     <td>${s.registered ? `<button onclick="approveDevice(${s.id})">Allow a new device</button>` : ""}</td></tr>`).join("") + `</table>`
    : `<span class="muted">No students yet.</span>`);
}
async function approveDevice(id) {
  if (!confirm("Let this student register again from a new device? The old device stops working.")) return;
  const r = await post(`/api/lecturer/students/${id}/approve-device`);
  if (!r.ok) return fail(r);
  say("Done. The student can register again.", "ok"); refresh();
}
window.approveDevice = approveDevice;

// ---- live class -------------------------------------------------------------------------
async function renderLive() {
  if (!courseId) return;
  const sr = await api(`/api/lecturer/courses/${courseId}/sessions`);
  if (!sr.ok) return;
  sessions = sr.body;
  if (!sessionId || !sessions.find((s) => s.id === sessionId)) {
    const open = sessions.find((s) => s.status === "open");
    sessionId = open ? open.id : (sessions[0] ? sessions[0].id : null);
  }
  const pick = sessions.map((s) => `<option value="${s.id}" ${s.id === sessionId ? "selected" : ""}>${esc(s.start.replace("T", " ").slice(0, 16))} - ${s.status}</option>`).join("");
  if (lastHtml.sessionpick !== pick) { lastHtml.sessionpick = pick; $("sessionpick").innerHTML = pick; }
  const cur = sessions.find((s) => s.id === sessionId);
  $("sessioninfo").textContent = cur ? `Session ${cur.status}, ${cur.start.replace("T", " ")} to ${cur["end"].slice(11, 16)}`
    : "No session yet. Start one from Setup, or wait for the timetable.";
  $("endsession").disabled = !cur || cur.status !== "open";
  $("cancelsession").disabled = !cur || cur.status === "cancelled";
  $("exportsession").href = cur ? `/api/lecturer/sessions/${cur.id}/export.csv` : "#";
  $("exportcourse").href = `/api/lecturer/courses/${courseId}/export.csv`;
  if (cur) await renderAttendance(cur);
  else setHtml("attendance", "No session selected.");
  await renderPolls();
  await renderComments();
}
$("sessionpick").onchange = () => { sessionId = Number($("sessionpick").value); refresh(); };
$("endsession").onclick = async () => { if (!sessionId) return; const r = await post(`/api/lecturer/sessions/${sessionId}/end`); if (!r.ok) return fail(r); refresh(); };
$("cancelsession").onclick = async () => {
  if (!sessionId || !confirm("Cancel this session? No attendance will be recorded for it.")) return;
  const r = await post(`/api/lecturer/sessions/${sessionId}/cancel`); if (!r.ok) return fail(r); refresh();
};

async function renderAttendance(cur) {
  const r = await api(`/api/lecturer/sessions/${cur.id}/attendance`);
  if (!r.ok) return;
  const open = cur.status === "open";
  const rows = r.body.rows.map((s) => {
    const how = s.answered ? `${s.by_location} by location, ${s.by_tap} by tap` : "";
    const badge = !s.status ? `<span class="badge">${open ? "in progress" : "-"}</span>`
      : `<span class="badge ${s.status === "Present" ? "ok" : s.status === "Absent" ? "bad" : "warn"}">${s.status}</span>`;
    const edit = (!open && cur.status === "closed") ? `<select id="ov-${s.student_id}"><option>Present</option><option>Partial</option><option>Absent</option><option>Flagged</option></select>
        <input id="ovr-${s.student_id}" placeholder="Reason" style="width:140px"><button onclick="override(${s.student_id})">Override</button>` : "";
    return `<tr><td>${esc(s.student_number)}</td><td>${esc(s.name)}</td><td>${s.answered}/${s.total}</td><td>${how}</td><td>${badge}
      ${s.computed_status && s.status !== s.computed_status ? `<div class="muted">computed: ${s.computed_status}</div>` : ""}
      ${s.override_note ? `<div class="muted">${esc(s.override_note)}</div>` : ""}</td><td>${edit}</td></tr>`;
  }).join("");
  // keep half-typed override reasons: only rebuild when the data changed
  setHtml("attendance", `<table><tr><th>Number</th><th>Name</th><th>Checks</th><th>How</th><th>Status</th><th></th></tr>${rows}</table>`);
}
async function override(studentId) {
  const status = $("ov-" + studentId).value, reason = $("ovr-" + studentId).value;
  const r = await post(`/api/lecturer/sessions/${sessionId}/override`, { student_id: studentId, status, reason });
  if (!r.ok) return fail(r);
  say("Status changed.", "ok");
}
window.override = override;

async function renderPolls() {
  const r = await api(`/api/lecturer/courses/${courseId}/polls`);
  if (!r.ok) return;
  setHtml("polls", r.body.map((p) => {
    const total = p.options.reduce((a, o) => a + o.votes, 0) || 1;
    return `<div style="margin-bottom:12px"><b>${esc(p.question)}</b> <span class="badge ${p.status === "open" ? "ok" : ""}">${p.status}</span>
      ${p.status === "open" ? `<button onclick="closePoll(${p.id})">Close and show results</button>` : ""}
      ${p.options.map((o) => `<div>${esc(o.text)}${o.is_correct ? " (correct)" : ""} - ${o.votes}<div class="bar"><i style="width:${Math.round(100 * o.votes / total)}%"></i></div></div>`).join("")}</div>`;
  }).join("") || `<span class="muted">No polls yet.</span>`);
}
async function closePoll(id) { const r = await post(`/api/lecturer/polls/${id}/close`); if (!r.ok) return fail(r); refresh(); }
window.closePoll = closePoll;

function pollOptionsChanged() {
  const f = $("newpoll");
  const lines = f.options.value.split("\n").map((s) => s.trim()).filter(Boolean);
  const keep = f.correct_index.value;
  f.correct_index.innerHTML = `<option value="">No correct answer (opinion poll)</option>` + lines.map((l, i) => `<option value="${i}">${esc(l)}</option>`).join("");
  f.correct_index.value = keep;
}
$("newpoll").options.addEventListener("input", pollOptionsChanged);
pollOptionsChanged();

$("newpoll").onsubmit = async (ev) => {
  ev.preventDefault();
  const f = ev.target;
  const options = f.options.value.split("\n").map((s) => s.trim()).filter(Boolean);
  const r = await post(`/api/lecturer/courses/${courseId}/polls`, {
    question: f.question.value, options, correct_index: f.correct_index.value === "" ? null : Number(f.correct_index.value) });
  if (!r.ok) return fail(r);
  f.reset(); pollOptionsChanged(); say("Sent to students.", "ok"); refresh();
};

async function renderComments() {
  const r = await api(`/api/lecturer/courses/${courseId}/comments`);
  if (!r.ok) return;
  setHtml("comments", r.body.map((c) => `<div style="border-top:1px solid var(--line);padding:8px 0">
      <div>${esc(c.text)}</div><div class="muted">${esc(c.author)} - ${esc(c.created_at.replace("T", " ").slice(0, 16))}${c.session_id ? "" : " - sent while no session was open"}</div>
      ${c.popped_up === 1 ? `<button onclick="dismissComment(${c.id})">Hide from class</button>` : `<button onclick="popup(${c.id})">Show to the class (no name)</button>`}</div>`).join("")
    || `<span class="muted">None yet.</span>`);
}
async function popup(id) { const r = await post(`/api/lecturer/comments/${id}/popup`); if (!r.ok) return fail(r); refresh(); }
async function dismissComment(id) { const r = await post(`/api/lecturer/comments/${id}/dismiss`); if (!r.ok) return fail(r); refresh(); }
window.popup = popup; window.dismissComment = dismissComment;

// ---- lectures ---------------------------------------------------------------------------
async function renderLectures() {
  if (!courseId) return;
  const [sr, sm] = await Promise.all([api(`/api/lecturer/courses/${courseId}/sessions`), api(`/api/lecturer/courses/${courseId}/summaries`)]);
  if (!sr.ok || !sm.ok) return;
  const bySession = Object.fromEntries(sm.body.map((x) => [x.session_id, x]));
  const html = sr.body.filter((s) => s.status !== "cancelled").map((s) => {
    const x = bySession[s.id] || {};
    let state = `<span class="muted">No recording yet.</span>`;
    if (x.summary_id) {
      const badge = `<span class="badge ${x.status === "done" ? "ok" : x.status === "failed" ? "bad" : ""}">${x.status}</span>`;
      state = `${badge} ${x.status === "failed" ? `<span class="muted">${esc(x.error || "")}</span> <button onclick="retrySummary(${x.summary_id})">Retry</button>` : ""}
        <a class="btn" href="/api/lecturer/recordings/${x.summary_id}">Download MP4</a>
        ${x.text ? `<pre class="text">${esc(x.text)}</pre>` : ""}`;
    }
    return `<div style="border-top:1px solid var(--line);padding:10px 0"><b>${esc(s.start.replace("T", " ").slice(0, 16))}</b> <span class="muted">(${s.status})</span><br>${state}
      <form onsubmit="return uploadVideo(event, ${s.id})" class="row" style="margin-top:6px"><input type="file" name="file" accept="video/mp4" required>
      <button class="primary">${x.summary_id ? "Replace MP4" : "Upload MP4"}</button><span class="muted msg"></span></form></div>`;
  }).join("");
  // do not rebuild while a file is chosen but not yet uploaded
  if (document.activeElement && document.activeElement.closest && document.activeElement.closest("#lecturelist form")) return;
  setHtml("lecturelist", html || `<span class="muted">No sessions yet.</span>`);
}
async function uploadVideo(ev, id) {
  ev.preventDefault();
  const form = ev.target, msg = form.querySelector(".msg");
  msg.textContent = "Uploading... (large files take a while)";
  const r = await api(`/api/lecturer/sessions/${id}/video`, { method: "POST", body: new FormData(form) });
  if (!r.ok) { msg.textContent = (r.body && r.body.detail) || "Upload failed."; return false; }
  say("Uploaded. The summary is being prepared.", "ok"); lastHtml.lecturelist = null; leaveForm(form); refresh();
  return false;
}
async function retrySummary(id) { const r = await post(`/api/lecturer/summaries/${id}/retry`); if (!r.ok) return fail(r); refresh(); }
window.uploadVideo = uploadVideo; window.retrySummary = retrySummary;

// ---- homework ------------------------------------------------------------------------------------
$("newassign").onsubmit = async (ev) => {
  ev.preventDefault();
  if (!courseId) return say("Create a course first.", "warn");
  const r = await post(`/api/lecturer/courses/${courseId}/assignments`, { title: ev.target.title.value });
  if (!r.ok) return fail(r);
  ev.target.reset(); say("Assignment created.", "ok"); refresh();
};
async function renderHomework() {
  if (!courseId) return;
  const r = await api(`/api/lecturer/courses/${courseId}/homework`);
  if (!r.ok) return;
  if (document.activeElement && document.activeElement.closest && document.activeElement.closest("#homeworklist form")) return;
  setHtml("homeworklist", r.body.map((a) => `<div style="border-top:1px solid var(--line);padding:10px 0"><b>${esc(a.title)}</b>
    <div class="muted">Example solutions (hidden from students): ${a.dataset.length ? a.dataset.map((d) => `${d.neutral_id} (${d.source})`).join(", ") : "none yet"}</div>
    <form onsubmit="return addDataset(event, ${a.id})" class="row" style="margin:6px 0"><input type="file" name="file" accept="application/pdf" required>
      <button>Add a sample solution (PDF)</button><span class="muted msg"></span></form>
    ${a.submissions.map((s) => `<div class="note ${s.status === "done" ? "ok" : s.status === "failed" ? "bad" : ""}"><b>${esc(s.name)}</b> <span class="badge">${s.status}</span>
      ${s.status === "failed" ? `<span class="muted">${esc(s.error || "")}</span> <button onclick="retrySubmission(${s.id})">Retry</button>` : ""}
      ${s.review_text ? `<pre class="text">${esc(s.review_text)}</pre>` : ""}</div>`).join("") || `<span class="muted">No submissions yet.</span>`}</div>`).join("")
    || `<span class="muted">No assignments yet.</span>`);
}
async function addDataset(ev, id) {
  ev.preventDefault();
  const form = ev.target, msg = form.querySelector(".msg");
  const r = await api(`/api/lecturer/assignments/${id}/dataset`, { method: "POST", body: new FormData(form) });
  if (!r.ok) { msg.textContent = (r.body && r.body.detail) || "Upload failed."; return false; }
  say("Added as " + r.body.neutral_id + ".", "ok"); lastHtml.homeworklist = null; leaveForm(form); refresh();
  return false;
}
async function retrySubmission(id) { const r = await post(`/api/lecturer/submissions/${id}/retry`); if (!r.ok) return fail(r); refresh(); }
window.addDataset = addDataset; window.retrySubmission = retrySubmission;

// ---- refresh and live events ------------------------------------------------------------------------
let busy = false, again = false;
async function refresh() {
  if (busy) { again = true; return; }
  busy = true;
  try {
    await loadCourses();
    if (tab === "setup") await renderSetup();
    else if (tab === "live") await renderLive();
    else if (tab === "lectures") await renderLectures();
    else if (tab === "homework") await renderHomework();
  } finally {
    busy = false;
    if (again) { again = false; refresh(); }
  }
}

let es = null;
function connect() {
  if (es && es.readyState !== 2) return;
  es = new EventSource("/api/lecturer/events");
  es.onopen = () => $("live").classList.add("on");
  es.onerror = () => $("live").classList.remove("on");
  for (const n of ["table_changed", "poll_counts", "comment", "ai_job"]) es.addEventListener(n, () => refresh());
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) { connect(); refresh(); } });
setInterval(() => { if (!document.hidden && tab !== "setup") refresh(); }, 15000);

refresh(); connect();
