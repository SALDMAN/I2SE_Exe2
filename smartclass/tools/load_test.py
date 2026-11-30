"""Live test against a real server process (WP11, NFR-1/NFR-2).

Starts the server on a temporary database, creates N students, opens a 1-minute session, waits for the
spot check to arrive over SSE, then (after each student chose In class) sends N answers at once and reports the response times.
    python tools/load_test.py [N]
"""
import asyncio
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
N = int(sys.argv[1]) if len(sys.argv) > 1 else 200
PORT = 8791
BASE = f"http://127.0.0.1:{PORT}"
AUTH = ("lecturer", "demo")


async def main():
    tmp = tempfile.mkdtemp()
    env = {**os.environ, "SMARTCLASS_DATA": tmp, "PORT": str(PORT), "AI_MODE": "fake"}
    srv = subprocess.Popen([sys.executable, str(ROOT / "run.py")], cwd=ROOT, env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        async with httpx.AsyncClient(base_url=BASE, timeout=30) as admin:
            for _ in range(60):
                try:
                    await admin.get("/health")
                    break
                except httpx.HTTPError:
                    await asyncio.sleep(0.25)
            cid = (await admin.post("/api/lecturer/courses", json={"name": "Load"}, auth=AUTH)).json()["id"]
            csv_text = "\n".join(f"{1000 + i},Student {i}" for i in range(N))
            r = await admin.post(f"/api/lecturer/courses/{cid}/students", data={"csv_text": csv_text}, auth=AUTH)
            print("imported:", r.json())

            clients = [httpx.AsyncClient(base_url=BASE, timeout=30) for _ in range(N)]
            t0 = time.perf_counter()
            await asyncio.gather(*[c.post("/api/register", data={"student_number": str(1000 + i)})
                                   for i, c in enumerate(clients)])
            print(f"registered {N} students in {time.perf_counter() - t0:.1f}s")

            arrived = {}
            started = time.perf_counter()

            async def listen(i, c):
                async with c.stream("GET", "/api/events") as resp:
                    async for line in resp.aiter_lines():
                        if line.startswith("event: spot_check_open"):
                            arrived[i] = time.perf_counter()
                            return

            listeners = [asyncio.create_task(listen(i, c)) for i, c in enumerate(clients)]
            await asyncio.sleep(1.5)
            opened = time.perf_counter()
            r = await admin.post(f"/api/lecturer/courses/{cid}/start-now", json={"minutes": 1}, auth=AUTH)
            print("session:", r.json())
            sid = r.json()["session_id"]
            modes = await asyncio.gather(*[c.post(f"/api/sessions/{sid}/mode", json={"mode": "in_class"}) for c in clients])
            print("students chose in class:", sum(1 for m in modes if m.json().get("result") == "recorded"), "of", N)
            await asyncio.wait(listeners, timeout=15)
            lat = sorted(arrived[i] - opened for i in arrived)
            print(f"SSE: {len(arrived)}/{N} students were told about the spot check; "
                  f"median {statistics.median(lat):.2f}s, max {lat[-1]:.2f}s after the session started")

            st = (await clients[0].get("/api/state")).json()
            check_id = st["checks"][0]["id"]
            times = []

            async def answer(c):
                t = time.perf_counter()
                resp = await c.post(f"/api/spot-checks/{check_id}/respond", json={})
                times.append(time.perf_counter() - t)
                return resp.json()["result"]

            results = await asyncio.gather(*[answer(c) for c in clients])
            times.sort()
            print(f"answers: {results.count('recorded')} recorded of {N}; "
                  f"median {statistics.median(times) * 1000:.0f} ms, p95 {times[int(0.95 * N) - 1] * 1000:.0f} ms, "
                  f"max {times[-1] * 1000:.0f} ms")
            dup = await asyncio.gather(*[answer(clients[0]) for _ in range(5)])
            print("five more taps from one student:", dup)
            table = (await admin.get(f"/api/lecturer/sessions/1/attendance", auth=AUTH)).json()["rows"]
            print("lecturer table counts answered:", sum(1 for r in table if r["answered"] == 1), "of", N)
            for c in clients:
                await c.aclose()
            for t in listeners:
                t.cancel()
    finally:
        srv.terminate()


asyncio.run(main())
