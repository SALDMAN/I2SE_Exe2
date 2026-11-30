"""Drives the real pages in system Chrome. Throwaway verification script."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(r"C:\OOP\Assignment2\smartclass")
PY = ROOT / ".venv" / "Scripts" / "python.exe"
PORT = 8792
BASE = f"http://127.0.0.1:{PORT}"
AUTH = ("lecturer", "demo")
PDF = Path(tempfile.mkdtemp()) / "hw.pdf"
PDF.write_bytes(b"%PDF-1.4\n" + b"x" * 300)
MP4 = Path(tempfile.mkdtemp()) / "lec.mp4"
MP4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 500)

CLASS = {"latitude": 32.1055, "longitude": 35.2052}
FAR = {"latitude": 32.2055, "longitude": 35.2052}

results = []


def check(name, cond, extra=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))


env = {**os.environ, "SMARTCLASS_DATA": tempfile.mkdtemp(), "PORT": str(PORT), "AI_MODE": "fake"}
srv = subprocess.Popen([str(PY), str(ROOT / "run.py")], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(80):
        try:
            httpx.get(BASE + "/health"); break
        except httpx.HTTPError:
            time.sleep(0.25)
    api = httpx.Client(base_url=BASE, auth=AUTH, timeout=30)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        errors = []

        def ctx(geo=None, creds=None):
            kw = {"viewport": {"width": 390, "height": 844}}
            if geo:
                kw.update(geolocation=geo, permissions=["geolocation"])
            if creds:
                kw["http_credentials"] = {"username": creds[0], "password": creds[1]}
            c = browser.new_context(**kw)
            pg = c.new_page()
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.on("console", lambda m: errors.append(m.text) if m.type == "error" and "401" not in m.text else None)
            return pg

        # ---------------- lecturer: setup through the UI
        lec = ctx(geo=CLASS, creds=AUTH)
        lec.goto(BASE + "/lecturer")
        lec.fill("#newcourse input[name=name]", "OOP Demo")
        lec.click("#newcourse button")
        lec.wait_for_selector("#course option", state="attached")
        check("lecturer: course created and listed", "OOP Demo" in lec.inner_text("#course"))
        lec.select_option("#newlecture select[name=weekday]", "1")
        lec.fill("#newlecture input[name=start_time]", "09:00")
        lec.fill("#newlecture input[name=end_time]", "10:00")
        lec.click("#usemyloc")
        lec.wait_for_function("document.querySelector('#newlecture input[name=lat]').value !== ''")
        check("lecturer: 'use my location' fills the point",
              lec.input_value("#newlecture input[name=lat]").startswith("32.1055"))
        lec.fill("#newlecture input[name=radius_m]", "50")
        lec.click("#newlecture button.primary")
        lec.wait_for_selector("#slots table")
        check("lecturer: lecture saved with location and radius", "radius 50" in lec.inner_text("#slots"))
        lec.fill("#importform textarea", "1,Ann\n2,Bob\n3,Cy")
        lec.click("#importform button.primary")
        lec.wait_for_selector("#students table")
        check("lecturer: students imported", "Ann" in lec.inner_text("#students"))

        # ---------------- students register through the UI
        def student(n, geo):
            pg = ctx(geo=geo)
            pg.goto(BASE + "/student")
            pg.wait_for_selector("#regform")
            pg.fill("#num", n)
            pg.click("#regform button")
            pg.wait_for_selector("#app:not(.hidden)")
            return pg

        ann = student("1", CLASS)
        bob = student("2", FAR)
        cy = student("3", None)
        check("student: registers and sees own name", ann.inner_text("#who") == "Ann")
        check("student: live dot turns green", ann.wait_for_selector("#live.on", timeout=5000) is not None)

        # ---------------- start a 1-minute session; check opens straight away
        r = api.get("/api/lecturer/courses").json()
        slot_id = r[0]["slots"][0]["id"]
        api.post(f"/api/lecturer/courses/{r[0]['id']}/start-now", json={"minutes": 1, "slot_id": slot_id})
        for pg in (ann, bob, cy):                       # each student must choose In class before a check shows
            pg.get_by_role("button", name="I'm in class").click()
        ann.wait_for_selector("#checks .note.ok", timeout=15000)
        check("student in class: answered automatically by location", "automatically" in ann.inner_text("#checks"))
        bob.wait_for_selector("#checks .check", timeout=15000)
        bob.wait_for_function("document.querySelector('#checks').innerText.includes('do not seem to be')", timeout=15000)
        check("student far away: told they are outside, tap button stays", bob.locator("#checks button").count() == 1)
        bob.click("#checks button")
        bob.wait_for_selector("#checks .note.ok", timeout=10000)
        check("student far away: tap works", "with a tap" in bob.inner_text("#checks"))
        cy.wait_for_selector("#checks .check", timeout=15000)
        cy.click("#checks button")
        cy.wait_for_selector("#checks .note.ok", timeout=10000)
        check("student without location: tap works", "with a tap" in cy.inner_text("#checks"))

        lec.click("#tabs button[data-tab=live]")
        lec.wait_for_selector("#attendance table", timeout=10000)
        txt = lec.inner_text("#attendance")
        check("lecturer: live table shows location and tap answers", "1 by location" in txt and "1 by tap" in txt, txt[:200])

        # ---------------- quiz
        cid = r[0]["id"]
        lec.fill("#newpoll input[name=question]", "2+2?")
        lec.fill("#newpoll textarea", "3\n4")
        lec.select_option("#newpoll select[name=correct_index]", "1")
        lec.click("#newpoll button.primary")
        ann.wait_for_selector("#pollbox button.opt", timeout=10000)
        check("quiz: options reach the student without the answer", "(correct)" not in ann.inner_text("#pollbox"))
        ann.click("#pollbox button.opt:nth-of-type(2)")
        ann.wait_for_selector("#pollbox .note.ok", timeout=5000)
        check("quiz: vote recorded", "vote is in" in ann.inner_text("#pollbox"))
        lec.wait_for_selector("#polls .badge.ok", timeout=10000)
        lec.click("#polls button:has-text('Close')")
        ann.wait_for_function("document.querySelector('#pollbox').innerText.includes('You got it right')", timeout=10000)
        check("quiz: result and 'you got it right' after close", True)

        # ---------------- comments and pop-up
        ann.fill("#ctext", "Please repeat the mutex example")
        ann.click("#csend")
        lec.wait_for_selector("#comments button:has-text('Show to the class')", timeout=10000)
        check("comment: reaches lecturer with author", "Ann" in lec.inner_text("#comments"))
        lec.click("#comments button:has-text('Show to the class')")
        bob.wait_for_selector("#popups .banner", timeout=10000)
        check("comment pop-up: others see the text", "mutex" in bob.inner_text("#popups"))
        check("comment pop-up: no author name", "Ann" not in bob.inner_text("#popups"))

        # ---------------- end session, upload a recording, summary appears for students
        api.post("/api/lecturer/sessions/1/end")
        lec.click("#tabs button[data-tab=lectures]")
        lec.wait_for_selector("#lecturelist input[type=file]", timeout=10000)
        lec.set_input_files("#lecturelist input[type=file]", str(MP4))
        lec.click("#lecturelist button.primary")
        bob.wait_for_function("document.querySelector('#lectures').innerText.includes('Summary (demo)')", timeout=20000)
        check("summary: student sees the AI summary", True)
        link = bob.locator("#lectures a:has-text('Download')").first.get_attribute("href")
        d = httpx.Client(base_url=BASE, cookies={c['name']: c['value'] for c in bob.context.cookies()}).get(link)
        check("recording: enrolled student can download the MP4", d.status_code == 200 and d.content.startswith(b"\x00\x00\x00\x18ftyp"))

        # ---------------- homework
        lec.click("#tabs button[data-tab=homework]")
        lec.fill("#newassign input[name=title]", "Homework 1")
        lec.set_input_files("#newassign input[type=file]", str(PDF))
        lec.fill("#newassign input[name=deadline]", "2099-12-31T23:59")
        lec.click("#newassign button")
        lec.wait_for_selector("#homeworklist form", timeout=10000)
        lec.set_input_files("#homeworklist form:has-text('Add a sample solution') input[type=file]", str(PDF))
        lec.click("#homeworklist form:has-text('Add a sample solution') button")
        lec.wait_for_function("document.querySelector('#homeworklist').innerText.includes('doc-1')", timeout=10000)
        check("homework: lecturer adds a hidden sample solution", True)
        ann.wait_for_selector("#homework form", timeout=10000)
        ann.set_input_files("#homework input[type=file]", str(PDF))
        ann.click("#homework form button.primary")
        ann.wait_for_function("document.querySelector('#homework').innerText.includes('Review (demo)')", timeout=20000)
        check("homework: student review does not show the similarity note", "Compared with" not in ann.inner_text("#homework"))
        check("homework: review has no document ids", "doc-" not in ann.inner_text("#homework"))
        lec.wait_for_function("document.querySelector('#homeworklist').innerText.includes('Ann')", timeout=15000)
        lec.click("#homeworklist tr:has-text('Ann')")
        lec.wait_for_function("document.querySelector('#homeworklist').innerText.includes('Review (demo)')", timeout=15000)
        lec_text = lec.inner_text("#homeworklist")
        check("homework: lecturer sees the version with the similarity note",
              "Similarity note (only you see this)" in lec_text and "Compared with" in lec_text and "Version 1" in lec_text)

        # ---------------- sleeping phone: page reconnects and re-reads state on wake
        ann.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        check("no JavaScript errors on any page", not errors, "; ".join(errors[:3]))
        browser.close()
finally:
    srv.terminate()

bad = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(bad)}/{len(results)} checks passed")
sys.exit(1 if bad else 0)
