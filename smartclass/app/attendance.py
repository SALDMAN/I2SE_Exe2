import random
from datetime import datetime, timedelta

from . import csvio, xlsxio
from .clock import from_str, to_str
from .db import IntegrityError
from .location import LocationChecker

STATUSES = ("Present", "Partial", "Absent", "Flagged", "Online")
MODES = ("in_class", "online")


class AttendanceService:
    def __init__(self, db, clock, hub, rng=None, locator=None):
        self.db = db
        self.clock = clock
        self.hub = hub
        self.rng = rng or random.SystemRandom()      # secrets-grade by default (NFR-6)
        self.locator = locator or LocationChecker()

    # ---- sessions ------------------------------------------------------------------
    def open_due_sessions(self, now):
        """Open a session for every timetable slot that is running now and has none today (FR-3.1)."""
        day = now.strftime("%Y-%m-%d")
        hhmm = now.strftime("%H:%M")
        slots = self.db.all(
            "SELECT * FROM timetable_slot WHERE weekday=? AND start_time<=? AND end_time>?",
            (now.weekday(), hhmm, hhmm))
        opened = []
        for slot in slots:
            if self.db.one("SELECT 1 FROM session WHERE slot_id=? AND day=?", (slot["id"], day)):
                continue
            start = from_str(f"{day}T{slot['start_time']}:00")
            end = from_str(f"{day}T{slot['end_time']}:00")
            course = self.db.one("SELECT * FROM course WHERE id=?", (slot["course_id"],))
            try:
                opened.append(self._create_session(course, slot, start, end, now, slot_id=slot["id"]))
            except IntegrityError:
                pass            # another tick got there first
        return opened

    def start_now(self, course_id, minutes, slot_id=None):
        """Demo shortcut: open a session right now for `minutes`. Location comes from the slot if given."""
        now = self.clock.now()
        course = self.db.one("SELECT * FROM course WHERE id=?", (course_id,))
        if not course:
            raise ValueError("unknown course")
        if self.open_session(course_id):
            raise ValueError("this course already has an open session")
        if not (1 <= minutes <= 240):
            raise ValueError("minutes must be 1 to 240")
        slot = None
        if slot_id is not None:
            slot = self.db.one("SELECT * FROM timetable_slot WHERE id=? AND course_id=?", (slot_id, course_id))
            if not slot:
                raise ValueError("unknown lecture")
        return self._create_session(course, slot, now, now + timedelta(minutes=minutes), now, slot_id=None)

    def _create_session(self, course, slot, start, end, now, slot_id):
        eff_start = max(now, start)
        sid = self.db.execute(
            'INSERT INTO session(course_id, slot_id, day, start, "end", status, lat, lng, radius_m) '
            "VALUES (?,?,?,?,?,'open',?,?,?)",
            (course["id"], slot_id, start.strftime("%Y-%m-%d"), to_str(start), to_str(end),
             slot["lat"] if slot else None, slot["lng"] if slot else None, slot["radius_m"] if slot else None))
        for opens, closes in self._draw_checks(course, eff_start, end):
            self.db.execute("INSERT INTO spot_check(session_id, opens_at, closes_at) VALUES (?,?,?)",
                            (sid, to_str(opens), to_str(closes)))
        self.hub.publish("lecturer", "table_changed", {"session_id": sid})
        self.hub.publish(f"course:{course['id']}", "state", {})
        return sid

    def _draw_checks(self, course, eff_start, end):
        """M hidden random times, never overlapping, at least one (FR-4.1)."""
        duration = (end - eff_start).total_seconds()
        if duration <= 0:
            return []
        m, w = course["m"], float(course["window_seconds"])
        if m * w > duration:
            m = max(1, int(duration // w))
            w = min(w, duration / m)
        w = max(1, int(w))
        available = max(0.0, duration - m * w)
        offsets = sorted(self.rng.uniform(0, available) for _ in range(m))
        checks = []
        for i, off in enumerate(offsets):
            opens = eff_start + timedelta(seconds=int(off) + i * w)
            closes = min(opens + timedelta(seconds=w), end)
            checks.append((opens, closes))
        return checks

    def open_session(self, course_id):
        return self.db.one("SELECT * FROM session WHERE course_id=? AND status='open' ORDER BY id DESC LIMIT 1",
                           (course_id,))

    def cancel_session(self, session_id):
        n = self.db.rowcount("UPDATE session SET status='cancelled' WHERE id=? AND status!='cancelled'",
                             (session_id,))
        if not n:
            raise ValueError("unknown or already cancelled session")
        self.db.execute("UPDATE spot_check SET status='closed' WHERE session_id=?", (session_id,))
        self.db.execute("DELETE FROM attendance_record WHERE session_id=?", (session_id,))
        s = self.db.one("SELECT course_id FROM session WHERE id=?", (session_id,))
        self.hub.publish("lecturer", "table_changed", {"session_id": session_id})
        self.hub.publish(f"course:{s['course_id']}", "state", {})

    # ---- spot checks -----------------------------------------------------------------------
    def update_spot_checks(self, now):
        t = to_str(now)
        rows = self.db.all(
            "SELECT sc.*, s.course_id FROM spot_check sc JOIN session s ON s.id=sc.session_id "
            "WHERE sc.status!='closed' AND s.status='open'")
        for sc in rows:
            if sc["closes_at"] <= t:
                self.db.execute("UPDATE spot_check SET status='closed' WHERE id=?", (sc["id"],))
                self.hub.publish(f"course:{sc['course_id']}", "state", {})
            elif sc["opens_at"] <= t and sc["status"] == "scheduled":
                self.db.execute("UPDATE spot_check SET status='open' WHERE id=?", (sc["id"],))
                left = int((from_str(sc["closes_at"]) - now).total_seconds())
                self.hub.publish(f"course:{sc['course_id']}", "spot_check_open",
                                 {"id": sc["id"], "seconds_left": left})

    def close_due_sessions(self, now):
        t = to_str(now)
        closed = []
        for s in self.db.all("SELECT * FROM session WHERE status='open' AND \"end\"<=?", (t,)):
            self.db.execute("UPDATE session SET status='closed' WHERE id=?", (s["id"],))
            self.db.execute("UPDATE spot_check SET status='closed' WHERE session_id=?", (s["id"],))
            self.compute_statuses(s["id"])
            self.hub.publish("lecturer", "table_changed", {"session_id": s["id"]})
            self.hub.publish(f"course:{s['course_id']}", "state", {})
            closed.append(s["id"])
        return closed

    def end_session_now(self, session_id):
        """Lecturer ends a session early (demo and real use)."""
        s = self.db.one("SELECT * FROM session WHERE id=? AND status='open'", (session_id,))
        if not s:
            raise ValueError("no such open session")
        self.db.execute('UPDATE session SET "end"=? WHERE id=?', (to_str(self.clock.now()), session_id))
        return self.close_due_sessions(self.clock.now())

    # ---- answers ---------------------------------------------------------------------------------
    def answer_by_tap(self, student, spot_check_id):
        err = self._validate(student, spot_check_id)
        if err:
            return err
        return self._record(student, spot_check_id, "tap", None)

    def answer_by_location(self, student, spot_check_id, lat, lng):
        err = self._validate(student, spot_check_id)
        if err:
            return err
        sc = self.db.one("SELECT session_id FROM spot_check WHERE id=?", (spot_check_id,))
        session = self.db.one("SELECT * FROM session WHERE id=?", (sc["session_id"],))
        inside, dist = self.locator.is_inside(lat, lng, session)
        if not inside:
            if dist is None:
                return {"result": "outside", "reason": "no_location"}
            # the distance is shown to the student so a too small radius can be spotted; no coordinates are returned
            return {"result": "outside", "reason": "not_inside_radius",
                    "distance_m": int(round(dist)), "radius_m": int(round(session["radius_m"]))}
        return self._record(student, spot_check_id, "location", dist)

    def _validate(self, student, spot_check_id):
        sc = self.db.one("SELECT sc.*, s.course_id, s.status AS session_status FROM spot_check sc "
                         "JOIN session s ON s.id=sc.session_id WHERE sc.id=?", (spot_check_id,))
        if not sc:
            return {"result": "rejected", "reason": "unknown_check"}
        mode = self._mode_of(sc["session_id"], student["id"])
        if mode is None:
            return {"result": "rejected", "reason": "choose_first"}
        if mode == "online":
            return {"result": "rejected", "reason": "online_student"}
        if not student["device_token"]:
            return {"result": "rejected", "reason": "no_device_token"}
        if not self.db.one("SELECT 1 FROM enrollment WHERE course_id=? AND student_id=?",
                           (sc["course_id"], student["id"])):
            return {"result": "rejected", "reason": "not_enrolled"}
        t = to_str(self.clock.now())
        if sc["session_status"] != "open" or not (sc["opens_at"] <= t < sc["closes_at"]):
            return {"result": "rejected", "reason": "window_closed"}
        return None

    def _record(self, student, spot_check_id, method, distance):
        try:
            self.db.execute(
                "INSERT INTO response(spot_check_id, student_id, device_token, timestamp, method, distance_m) "
                "VALUES (?,?,?,?,?,?)",
                (spot_check_id, student["id"], student["device_token"], to_str(self.clock.now()),
                 method, None if distance is None else round(distance, 1)))
        except IntegrityError:
            return {"result": "already_answered"}
        sc = self.db.one("SELECT session_id FROM spot_check WHERE id=?", (spot_check_id,))
        self.hub.publish("lecturer", "table_changed", {"session_id": sc["session_id"]})
        return {"result": "recorded", "method": method}

    # ---- where: in class or online -----------------------------------------------------------------
    def _mode_of(self, session_id, student_id):
        row = self.db.one("SELECT mode FROM session_mode WHERE session_id=? AND student_id=?",
                          (session_id, student_id))
        return row["mode"] if row else None

    def choose_mode(self, student, session_id, mode):
        if mode not in MODES:
            return {"result": "rejected", "reason": "bad_mode"}
        s = self.db.one("SELECT * FROM session WHERE id=?", (session_id,))
        if not s:
            return {"result": "rejected", "reason": "unknown_session"}
        if s["status"] != "open":
            return {"result": "rejected", "reason": "session_closed"}
        if not self.db.one("SELECT 1 FROM enrollment WHERE course_id=? AND student_id=?",
                           (s["course_id"], student["id"])):
            return {"result": "rejected", "reason": "not_enrolled"}
        try:
            self.db.execute("INSERT INTO session_mode(session_id, student_id, mode, chosen_at) VALUES (?,?,?,?)",
                            (session_id, student["id"], mode, to_str(self.clock.now())))
        except IntegrityError:
            return {"result": "rejected", "reason": "already_chosen"}
        self._refresh_record(session_id, student["id"])
        self.hub.publish("lecturer", "table_changed", {"session_id": session_id})
        url = None
        if mode == "online":
            url = self.db.one("SELECT online_url FROM course WHERE id=?", (s["course_id"],))["online_url"] or ""
        return {"result": "recorded", "mode": mode, "online_url": url}

    def reset_choice(self, session_id, student_id):
        s = self.db.one("SELECT * FROM session WHERE id=?", (session_id,))
        if not s or s["status"] != "open":
            raise ValueError("the session is not open")
        if not self.db.one("SELECT 1 FROM enrollment WHERE course_id=? AND student_id=?",
                           (s["course_id"], student_id)):
            raise ValueError("the student is not enrolled in this course")
        self.db.execute("DELETE FROM session_mode WHERE session_id=? AND student_id=?", (session_id, student_id))
        self._refresh_record(session_id, student_id)
        self.hub.publish("lecturer", "table_changed", {"session_id": session_id})

    def _refresh_record(self, session_id, student_id):
        """Records are made at close; only update when one already exists."""
        if self.db.one("SELECT 1 FROM attendance_record WHERE session_id=? AND student_id=?",
                       (session_id, student_id)):
            self.compute_statuses(session_id)

    def student_sessions(self, student):
        out = []
        for s in self.db.all(
                "SELECT s.id, s.course_id, c.name, c.online_url FROM session s "
                "JOIN course c ON c.id=s.course_id "
                "JOIN enrollment e ON e.course_id=s.course_id AND e.student_id=? "
                "WHERE s.status='open' ORDER BY s.id", (student["id"],)):
            mode = self._mode_of(s["id"], student["id"])
            answered = self.db.one(
                "SELECT COUNT(*) c FROM response r JOIN spot_check sc ON sc.id=r.spot_check_id "
                "WHERE sc.session_id=? AND r.student_id=?", (s["id"], student["id"]))["c"]
            out.append({"session_id": s["id"], "course_id": s["course_id"], "course": s["name"], "mode": mode,
                        "answered": answered,
                        "online_url": (s["online_url"] or "") if mode == "online" else None})
        return out

    # ---- status -----------------------------------------------------------------------------------
    def compute_statuses(self, session_id):
        s = self.db.one("SELECT * FROM session WHERE id=?", (session_id,))
        if not s or s["status"] == "cancelled":
            return
        course = self.db.one("SELECT * FROM course WHERE id=?", (s["course_id"],))
        total = self.db.one("SELECT COUNT(*) c FROM spot_check WHERE session_id=?", (session_id,))["c"]
        need = min(course["n"], total) if total else 0
        online = {r["student_id"] for r in self.db.all(
            "SELECT student_id FROM session_mode WHERE session_id=? AND mode='online'", (session_id,))}
        resp = [r for r in self.db.all(
            "SELECT r.student_id, r.device_token FROM response r JOIN spot_check sc ON sc.id=r.spot_check_id "
            "WHERE sc.session_id=?", (session_id,)) if r["student_id"] not in online]
        tokens_of, students_of = {}, {}
        for r in resp:
            tokens_of.setdefault(r["student_id"], set()).add(r["device_token"])
            students_of.setdefault(r["device_token"], set()).add(r["student_id"])
        flagged = {sid for sid, toks in tokens_of.items() if len(toks) > 1}
        for toks, sids in students_of.items():
            if len(sids) > 1:
                flagged |= sids
        enrolled = self.db.all("SELECT student_id FROM enrollment WHERE course_id=?", (s["course_id"],))
        counts = {r["student_id"]: 0 for r in resp}
        for r in resp:
            counts[r["student_id"]] += 1
        for e in enrolled:
            sid = e["student_id"]
            answered = counts.get(sid, 0)
            if sid in online:
                status = "Online"
            elif sid in flagged:
                status = "Flagged"
            elif answered == 0:
                status = "Absent"
            elif answered >= need:
                status = "Present"
            else:
                status = "Partial"
            self.db.execute(
                "INSERT INTO attendance_record(session_id, student_id, answered, total, status) VALUES (?,?,?,?,?) "
                "ON CONFLICT(session_id, student_id) DO UPDATE SET answered=excluded.answered, "
                "total=excluded.total, status=excluded.status", (session_id, sid, answered, total, status))

    def override_status(self, session_id, student_id, status, reason):
        if status not in STATUSES:
            raise ValueError("status must be one of " + ", ".join(STATUSES))
        if not (reason or "").strip():
            raise ValueError("a reason is required")
        n = self.db.rowcount(
            "UPDATE attendance_record SET override_status=?, override_note=? WHERE session_id=? AND student_id=?",
            (status, reason.strip(), session_id, student_id))
        if not n:
            raise ValueError("no attendance record yet (the session may still be open)")
        self.hub.publish("lecturer", "table_changed", {"session_id": session_id})

    # ---- reading ---------------------------------------------------------------------------------------
    def session_table(self, session_id):
        s = self.db.one("SELECT * FROM session WHERE id=?", (session_id,))
        if not s:
            raise ValueError("unknown session")
        total = self.db.one("SELECT COUNT(*) c FROM spot_check WHERE session_id=?", (session_id,))["c"]
        rows = []
        for st in self.db.all(
                "SELECT st.id, st.student_number, st.name FROM student st JOIN enrollment e ON e.student_id=st.id "
                "WHERE e.course_id=? ORDER BY st.student_number", (s["course_id"],)):
            resp = self.db.all(
                "SELECT r.method FROM response r JOIN spot_check sc ON sc.id=r.spot_check_id "
                "WHERE sc.session_id=? AND r.student_id=?", (session_id, st["id"]))
            rec = self.db.one("SELECT * FROM attendance_record WHERE session_id=? AND student_id=?",
                              (session_id, st["id"]))
            where = self._mode_of(session_id, st["id"])
            if where == "online":
                resp = []                      # an online student's answers are ignored
            rows.append({
                "student_id": st["id"], "student_number": st["student_number"], "name": st["name"],
                "where": where,
                "answered": len(resp), "total": total,
                "by_location": sum(1 for r in resp if r["method"] == "location"),
                "by_tap": sum(1 for r in resp if r["method"] == "tap"),
                "computed_status": rec["status"] if rec else None,
                "status": (rec["override_status"] or rec["status"]) if rec else None,
                "override_note": rec["override_note"] if rec else None,
            })
        return {"session": dict(s), "rows": rows}

    def sessions_of_course(self, course_id):
        return [dict(r) for r in self.db.all(
            "SELECT * FROM session WHERE course_id=? ORDER BY id DESC", (course_id,))]

    def counted_sessions(self, course_id):
        """Closed lectures that count: a check opened, or someone chose a mode (oldest first)."""
        return [r["id"] for r in self.db.all(
            "SELECT s.id FROM session s WHERE s.course_id=? AND s.status='closed' AND ("
            " EXISTS (SELECT 1 FROM spot_check sc WHERE sc.session_id=s.id "
            "  AND sc.status IN ('open','closed') AND sc.opens_at < s.\"end\")"
            " OR EXISTS (SELECT 1 FROM session_mode m WHERE m.session_id=s.id)) ORDER BY s.id", (course_id,))]

    @staticmethod
    def attendance_rate(present_or_online, counted):
        return round(100 * present_or_online / counted) if counted else None

    def course_percentages(self, course_id):
        """Share of counted lectures where the effective status was Present or Online."""
        counted = self.counted_sessions(course_id)
        out = {}
        for st in self.db.all("SELECT student_id FROM enrollment WHERE course_id=?", (course_id,)):
            n = 0
            for sid in counted:
                rec = self.db.one("SELECT * FROM attendance_record WHERE session_id=? AND student_id=?",
                                  (sid, st["student_id"]))
                if rec and (rec["override_status"] or rec["status"]) in ("Present", "Online"):
                    n += 1
            out[st["student_id"]] = self.attendance_rate(n, len(counted))
        return out

    def export_session(self, session_id) -> bytes:
        t = self.session_table(session_id)
        return csvio.to_csv_bytes(
            ["student_number", "name", "answered", "total", "status", "override_note"],
            [[r["student_number"], r["name"], r["answered"], r["total"], r["status"] or "", r["override_note"] or ""]
             for r in t["rows"]])

    def export_course_xlsx(self, course_id) -> bytes:
        """One row per student, one column per counted lecture (oldest first); overrides on a second sheet."""
        counted = self.counted_sessions(course_id)
        students = self.db.all(
            "SELECT st.id, st.student_number, st.name FROM student st JOIN enrollment e ON e.student_id=st.id "
            "WHERE e.course_id=? ORDER BY st.student_number", (course_id,))
        by_id = {s["id"]: s for s in students}
        labels, cells, overrides = [], {}, []
        for sid in counted:
            start = self.db.one("SELECT start FROM session WHERE id=?", (sid,))["start"]
            label = f"{start[:10]} {start[11:16]}"
            labels.append(label)
            for r in self.session_table(sid)["rows"]:
                cells[(sid, r["student_id"])] = (r["status"] or "Absent", False)
            for rec in self.db.all(
                    "SELECT student_id, override_status, override_note FROM attendance_record "
                    "WHERE session_id=? AND override_status IS NOT NULL", (sid,)):
                if rec["student_id"] in by_id:
                    cells[(sid, rec["student_id"])] = (rec["override_status"], True)
                    st = by_id[rec["student_id"]]
                    overrides.append([label, st["student_number"], st["name"], rec["override_status"],
                                      rec["override_note"] or ""])
        rows = [["Email", "Name"] + labels + list(STATUSES) + ["Attendance rate"]]
        for st in students:
            got = [cells.get((sid, st["id"]), ("Absent", False)) for sid in counted]
            plain = [g[0] for g in got]
            ok = plain.count("Present") + plain.count("Online")
            rows.append([st["student_number"], st["name"]] + [g[0] + ("*" if g[1] else "") for g in got]
                        + [plain.count(s) for s in STATUSES] + [self.attendance_rate(ok, len(counted))])
        return xlsxio.write_xlsx([("Attendance", rows),
                                  ("Overrides", [["Lecture", "Email", "Name", "Status", "Reason"]] + overrides)])

    def student_checks(self, student):
        """What the student page needs: open checks (no future times), and the open sessions."""
        now = to_str(self.clock.now())
        out = []
        for sc in self.db.all(
                "SELECT sc.id, sc.closes_at, s.id AS session_id, s.course_id, "
                "(s.lat IS NOT NULL AND s.lng IS NOT NULL AND s.radius_m IS NOT NULL) AS has_point "
                "FROM spot_check sc JOIN session s ON s.id=sc.session_id "
                "JOIN enrollment e ON e.course_id=s.course_id AND e.student_id=? "
                "JOIN session_mode m ON m.session_id=s.id AND m.student_id=? AND m.mode='in_class' "
                "WHERE s.status='open' AND sc.opens_at<=? AND sc.closes_at>?",
                (student["id"], student["id"], now, now)):
            resp = self.db.one("SELECT method FROM response WHERE spot_check_id=? AND student_id=?",
                               (sc["id"], student["id"]))
            out.append({"id": sc["id"], "course_id": sc["course_id"], "has_point": bool(sc["has_point"]),
                        "seconds_left": int((from_str(sc["closes_at"]) - self.clock.now()).total_seconds()),
                        "answered": resp["method"] if resp else None})
        return out

    def student_history(self, student):
        """The student's own results per closed session."""
        out = []
        for r in self.db.all(
                "SELECT ar.*, s.start, s.course_id, c.name AS course FROM attendance_record ar "
                "JOIN session s ON s.id=ar.session_id JOIN course c ON c.id=s.course_id "
                "WHERE ar.student_id=? ORDER BY s.id DESC LIMIT 20", (student["id"],)):
            out.append({"course_id": r["course_id"], "course": r["course"], "start": r["start"], "answered": r["answered"], "total": r["total"],
                        "status": r["override_status"] or r["status"]})
        return out
