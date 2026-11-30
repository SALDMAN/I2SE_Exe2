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
const post = (path, data) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data ?? {}) });

function say(text, kind) {
  $("msg").innerHTML = text ? `<div class="note ${kind || ""}">${esc(text)}</div>` : "";
  if (text) setTimeout(() => { if ($("msg").textContent === text) $("msg").innerHTML = ""; }, 6000);
}
function fail(r) { say(detailOf(r, "Something went wrong."), "bad"); return false; }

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
  const r = await post("/api/lecturer/courses", { name: f.get("name"), m: +f.get("m"), n: +f.get("n"), window_seconds: +f.get("window_seconds"), online_url: f.get("online_url") });
  if (!r.ok) return fail(r);
  ev.target.reset();
  await loadCourses(r.body.id);
  say("Course created.", "ok");
  refresh();
};

$("saveonline").onclick = async () => {
  if (!courseId) return say("Create a course first.", "warn");
  const r = await post(`/api/lecturer/courses/${courseId}/online-link`, { online_url: $("onlineurl").value });
  if (!r.ok) return fail(r);
  say("Meeting link saved.", "ok");
  await loadCourses(); refresh();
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

$("copylink").onclick = async () => {
  const box = $("studentlink");
  try {
    if (!navigator.clipboard) throw new Error("no clipboard");
    await navigator.clipboard.writeText(box.value);
    $("copymsg").textContent = "Copied.";
  } catch (e) {
    box.focus(); box.select();
    $("copymsg").textContent = "Press Ctrl+C to copy.";
  }
};

async function renderSetup() {
  const c = courses.find((x) => x.id === courseId);
  if (!c) { setHtml("slots", "Pick or create a course first."); return; }
  // Do not overwrite what the lecturer is typing; refill only when another course is selected or the field is idle.
  if (document.activeElement !== $("onlineurl") && $("onlineurl").dataset.course !== String(c.id) + "|" + c.online_url) {
    $("onlineurl").value = c.online_url || "";
    $("onlineurl").dataset.course = String(c.id) + "|" + c.online_url;
  }
  const link = `${location.origin}/course/${c.id}`;
  if ($("studentlink").value !== link) $("copymsg").textContent = "";
  $("studentlink").value = link;
  setHtml("slots", c.slots.length ? `<table><tr><th>Day</th><th>Time</th><th>Classroom location</th></tr>` + c.slots.map((s) =>
    `<tr><td>${DAYS[s.weekday]}</td><td>${esc(s.start_time)}-${esc(s.end_time)}</td><td>${s.lat == null ? "none (everyone taps)" : `${s.lat.toFixed(5)}, ${s.lng.toFixed(5)}, radius ${s.radius_m} m`}</td></tr>`).join("") + `</table>`
    : "No lectures yet. Add one below.");
  $("nowslot").innerHTML = `<option value="">No location</option>` + c.slots.map((s) =>
    `<option value="${s.id}">${DAYS[s.weekday]} ${esc(s.start_time)}${s.lat == null ? "" : " (with location)"}</option>`).join("");
  const r = await api(`/api/lecturer/courses/${courseId}/students`);
  if (!r.ok) return;
  setHtml("students", r.body.length ? `<table><tr><th>Email</th><th>Name</th><th>Device</th><th>Attendance</th><th></th></tr>` + r.body.map((s) =>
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
  $("exportcourse").href = `/api/lecturer/courses/${courseId}/export.xlsx`;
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
      : `<span class="badge ${s.status === "Present" ? "ok" : s.status === "Absent" ? "bad" : "warn"}">${esc(s.status)}</span>`;
    const edit = (!open && cur.status === "closed") ? `<select id="ov-${s.student_id}"><option>Present</option><option>Partial</option><option>Absent</option><option>Flagged</option><option>Online</option></select>
        <input id="ovr-${s.student_id}" placeholder="Reason" style="width:140px"><button onclick="override(${s.student_id})">Override</button>` : "";
    const where = s.where === "in_class" ? "In class" : s.where === "online" ? "Online" : "not chosen";
    const reset = (open && s.where) ? `<button onclick="resetChoice(${s.student_id})">Reset choice</button>` : "";
    return `<tr><td>${esc(s.student_number)}</td><td>${esc(s.name)}</td><td>${where} ${reset}</td><td>${s.answered}/${s.total}</td><td>${how}</td><td>${badge}
      ${s.computed_status && s.status !== s.computed_status ? `<div class="muted">computed: ${esc(s.computed_status)}</div>` : ""}
      ${s.override_note ? `<div class="muted">${esc(s.override_note)}</div>` : ""}</td><td>${edit}</td></tr>`;
  }).join("");
  // keep half-typed override reasons: only rebuild when the data changed
  setHtml("attendance", `<table><tr><th>Email</th><th>Name</th><th>Where</th><th>Checks</th><th>How</th><th>Status</th><th></th></tr>${rows}</table>`);
}
async function resetChoice(studentId) {
  if (!confirm("Let this student choose In class or Online again?")) return;
  const r = await post(`/api/lecturer/sessions/${sessionId}/students/${studentId}/reset-choice`);
  if (!r.ok) return fail(r);
  say("Choice reset. The student can choose again.", "ok"); lastHtml.attendance = null; refresh();
}
window.resetChoice = resetChoice;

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
  if (!r.ok) { msg.textContent = detailOf(r, "Upload failed."); return false; }
  say("Uploaded. The summary is being prepared.", "ok"); lastHtml.lecturelist = null; leaveForm(form); refresh();
  return false;
}
async function retrySummary(id) { const r = await post(`/api/lecturer/summaries/${id}/retry`); if (!r.ok) return fail(r); refresh(); }
window.uploadVideo = uploadVideo; window.retrySummary = retrySummary;

// ---- homework ------------------------------------------------------------------------------------
let openWork = null;             // {aid, sid}: the student whose versions are shown
const whenText = (t) => esc(String(t || "").replace("T", " ").slice(0, 16));
const shownStatus = (s) => (s === "running" ? "pending" : s);

$("newassign").onsubmit = async (ev) => {
  ev.preventDefault();
  if (!courseId) return say("Create a course first.", "warn");
  const r = await api(`/api/lecturer/courses/${courseId}/assignments`, { method: "POST", body: new FormData(ev.target) });
  if (!r.ok) return fail(r);
  leaveForm(ev.target); lastHtml.homeworklist = null; say("Assignment created.", "ok"); refresh();
};

function workHtml(w, aid) {
  const g = w.grade;
  const done = w.versions.filter((v) => v.status === "done");
  const gradable = done.length ? done[done.length - 1] : null;      // a grade goes to the latest finished version
  const versions = w.versions.map((v) => `<div class="note ${v.status === "done" ? "ok" : v.status === "failed" ? "bad" : ""}">
      <b>Version ${v.version}</b> <span class="badge">${esc(shownStatus(v.status))}</span> <span class="muted">${whenText(v.created_at)}</span>
      <a href="/api/lecturer/submissions/${v.id}/file">Download the PDF</a>
      ${v.status === "failed" ? `<span class="muted">${esc(v.error || "")}</span> <button type="button" onclick="retrySubmission(${v.id})">Retry</button>` : ""}
      ${v.status === "done" || v.status === "failed" ? `<button type="button" onclick="recheckSubmission(${v.id})">Check again</button>` : ""}
      ${v.review_text ? `<div><b>AI opinion</b></div><pre class="text">${esc(v.review_text)}</pre>` : ""}
      ${v.similarity_text ? `<div><b>Similarity note (only you see this)</b></div><pre class="text">${esc(v.similarity_text)}</pre>` : ""}</div>`).join("");
  return `<div style="border:1px solid var(--line);padding:8px;margin:8px 0"><b>${esc(w.name)}</b>
    <button type="button" onclick="closeStudent()">Close</button>${versions || `<div class="muted">No versions.</div>`}
    <form onsubmit="return saveGrade(event, ${aid}, ${w.student_id}, ${gradable ? gradable.id : "null"})" class="row" style="margin-top:8px">
      <div><label>Grade (0 to 100)</label><input type="number" name="grade" min="0" max="100" step="0.1" required value="${g ? esc(g.grade) : ""}"></div>
      <div><label>Comment</label><textarea name="comment" rows="2">${g ? esc(g.comment) : ""}</textarea></div>
      <button class="primary">Save</button><span class="muted msg">${gradable ? `Applies to version ${gradable.version}.` : "No finished version to grade yet."}</span></form>
    ${g ? `<div class="muted">Graded version ${g.version} of ${g.latest_version}.</div>` : ""}</div>`;
}

async function renderHomework() {
  if (!courseId) return;
  const r = await api(`/api/lecturer/courses/${courseId}/homework`);
  if (!r.ok) return;
  let work = null;
  const open = openWork;
  if (open) {
    const wr = await api(`/api/lecturer/assignments/${open.aid}/students/${open.sid}`);
    if (wr.ok) work = wr.body; else if (openWork === open) openWork = null;
  }
  if (document.activeElement && document.activeElement.closest && document.activeElement.closest("#homeworklist form")) return;
  setHtml("homeworklist", r.body.map((a) => {
    const rows = a.students.map((s) => `<tr style="cursor:pointer" tabindex="0" role="button" onclick="openStudent(${a.id}, ${s.student_id})" onkeydown="if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); openStudent(${a.id}, ${s.student_id}); }"><td>${esc(s.name)}</td><td>${s.versions}</td>
        <td><span class="badge ${s.latest_status === "done" ? "ok" : s.latest_status === "failed" ? "bad" : ""}">${esc(s.latest_status)}</span></td>
        <td>${s.grade ? `${esc(s.grade.grade)}/100` : "-"}</td></tr>`).join("");
    return `<div style="border-top:1px solid var(--line);padding:10px 0"><b>${esc(a.title)}</b>
    <div class="muted">Deadline: ${whenText(a.deadline) || "none"}${a.has_questions ? ` <a href="/api/lecturer/assignments/${a.id}/questions">Download the questions</a>` : ""}</div>
    <form onsubmit="return editAssignment(event, ${a.id})" class="row" style="margin:6px 0">
      <div><label>Title</label><input name="title" value="${esc(a.title)}" required></div>
      <div><label>New questions (PDF, optional)</label><input type="file" name="file" accept="application/pdf"></div>
      <div><label>Deadline</label><input type="datetime-local" step="1" name="deadline" value="${esc(String(a.deadline || "").slice(0, 19))}"></div>
      <button>Save changes</button><span class="muted msg"></span></form>
    <div class="muted">Example solutions (hidden from students): ${a.dataset.length ? a.dataset.map((d) => `${esc(d.neutral_id)} (${esc(d.source)})`).join(", ") : "none yet"}</div>
    <form onsubmit="return addDataset(event, ${a.id})" class="row" style="margin:6px 0"><input type="file" name="file" accept="application/pdf" required>
      <button>Add a sample solution (PDF)</button><span class="muted msg"></span></form>
    ${a.students.length ? `<table><tr><th>Student</th><th>Versions</th><th>Latest status</th><th>Grade</th></tr>${rows}</table>` : `<span class="muted">No submissions yet.</span>`}
    ${work && open.aid === a.id ? workHtml(work, open.aid) : ""}</div>`;
  }).join("") || `<span class="muted">No assignments yet.</span>`);
}
function openStudent(aid, sid) { openWork = { aid, sid }; lastHtml.homeworklist = null; refresh(); }
function closeStudent() { openWork = null; lastHtml.homeworklist = null; refresh(); }
async function editAssignment(ev, id) {
  ev.preventDefault();
  const form = ev.target, msg = form.querySelector(".msg");
  const r = await api(`/api/lecturer/assignments/${id}`, { method: "POST", body: new FormData(form) });
  if (!r.ok) { msg.textContent = detailOf(r, "Could not save."); return false; }
  say("Assignment saved.", "ok"); lastHtml.homeworklist = null; leaveForm(form); refresh();
  return false;
}
async function saveGrade(ev, aid, sid, submissionId) {
  ev.preventDefault();
  const form = ev.target, msg = form.querySelector(".msg");
  const raw = form.grade.value.trim();
  if (raw === "" || Number.isNaN(Number(raw))) { msg.textContent = "Enter a number from 0 to 100."; return false; }
  const r = await api(`/api/lecturer/assignments/${aid}/students/${sid}/grade`, {
    method: "PUT", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ grade: Number(raw), comment: form.comment.value, submission_id: submissionId }) });
  if (!r.ok) { msg.textContent = detailOf(r, "Could not save the grade."); return false; }
  say("Grade saved.", "ok"); lastHtml.homeworklist = null;
  if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
  refresh();
  return false;
}
async function addDataset(ev, id) {
  ev.preventDefault();
  const form = ev.target, msg = form.querySelector(".msg");
  const r = await api(`/api/lecturer/assignments/${id}/dataset`, { method: "POST", body: new FormData(form) });
  if (!r.ok) { msg.textContent = detailOf(r, "Upload failed."); return false; }
  say("Added as " + r.body.neutral_id + ".", "ok"); lastHtml.homeworklist = null; leaveForm(form); refresh();
  return false;
}
async function retrySubmission(id) { const r = await post(`/api/lecturer/submissions/${id}/retry`); if (!r.ok) return fail(r); lastHtml.homeworklist = null; refresh(); }
async function recheckSubmission(id) {
  const r = await post(`/api/lecturer/submissions/${id}/recheck`); if (!r.ok) return fail(r);
  say("The version is being checked again.", "ok"); lastHtml.homeworklist = null; refresh();
}
Object.assign(window, { addDataset, retrySubmission, recheckSubmission, openStudent, closeStudent, editAssignment, saveGrade });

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
