"""AI service behind one interface. FakeAiClient for tests and as the demo fallback; GeminiClient for real calls."""
import base64
import time

import httpx

BASE = "https://generativelanguage.googleapis.com"


class AiError(Exception):
    pass


class AiClient:
    def summarize_video(self, path) -> str:
        raise NotImplementedError

    def review_homework(self, pdf_path, dataset) -> str:
        """dataset: list of (neutral_id, pdf_path). Returns the review text."""
        raise NotImplementedError


class FakeAiClient(AiClient):
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []

    def summarize_video(self, path):
        self.calls.append(("summary", str(path)))
        if self.fail:
            raise AiError("the AI service is not available")
        return ("Summary (demo): this lecture introduced the main ideas of the topic, worked through "
                "one example, and ended with a short discussion.\n- Main idea\n- Worked example\n- Discussion")

    def review_homework(self, pdf_path, dataset):
        self.calls.append(("review", str(pdf_path), [d[0] for d in dataset]))
        if self.fail:
            raise AiError("the AI service is not available")
        n = len(dataset)
        comparison = (f"Compared with {n} other solution{'s' if n != 1 else ''}, your work is similar in length "
                      "and structure." if n else "There are no other solutions to compare with yet.")
        excerpt = "Example done right by another student: 'state the complexity, then give two tests'." if n else ""
        return ("Review (demo)\n1) Your work: clear and on topic. Add more tests.\n"
                f"2) Anonymous comparison: {comparison}\n3) {excerpt}").strip()


class GeminiClient(AiClient):
    def __init__(self, api_key, model="gemini-3.5-flash-lite", summary_timeout=600, review_timeout=120):
        self.key = api_key
        self.model = model
        self.summary_timeout = summary_timeout
        self.review_timeout = review_timeout

    # -- helpers ------------------------------------------------------------------------
    def _headers(self, extra=None):
        return {"x-goog-api-key": self.key, **(extra or {})}

    def _scrub(self, text):
        return str(text).replace(self.key, "<key>")

    def _generate(self, parts, timeout):
        try:
            r = httpx.post(f"{BASE}/v1beta/models/{self.model}:generateContent", headers=self._headers(),
                           json={"contents": [{"parts": parts}]}, timeout=timeout)
        except httpx.HTTPError as e:
            raise AiError(self._scrub(f"could not reach the AI service: {type(e).__name__}"))
        if r.status_code != 200:
            raise AiError(self._scrub(f"the AI service answered {r.status_code}: {r.text[:200]}"))
        try:
            parts_out = r.json()["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError, ValueError):
            raise AiError("the AI service returned no text")
        return "".join(p.get("text", "") for p in parts_out).strip()

    # -- features --------------------------------------------------------------------------------
    def summarize_video(self, path):
        deadline = time.monotonic() + self.summary_timeout
        size = path.stat().st_size

        def chunks(f):
            while True:
                b = f.read(1 << 20)
                if not b:
                    return
                yield b

        name = None
        try:
            start = httpx.post(
                f"{BASE}/upload/v1beta/files",
                headers=self._headers({"X-Goog-Upload-Protocol": "resumable", "X-Goog-Upload-Command": "start",
                                       "X-Goog-Upload-Header-Content-Length": str(size),
                                       "X-Goog-Upload-Header-Content-Type": "video/mp4"}),
                json={"file": {"display_name": "lecture"}}, timeout=60)
            start.raise_for_status()
            with open(path, "rb") as f:
                up = httpx.post(start.headers["x-goog-upload-url"],
                                headers={"Content-Length": str(size), "X-Goog-Upload-Offset": "0",
                                         "X-Goog-Upload-Command": "upload, finalize"},
                                content=chunks(f), timeout=self.summary_timeout)
            up.raise_for_status()
            meta = up.json()["file"]
            name, uri = meta["name"], meta["uri"]
            while meta.get("state") != "ACTIVE":
                if meta.get("state") == "FAILED":
                    raise AiError("the AI service could not process the video")
                if time.monotonic() > deadline:
                    raise AiError("timed out while the AI service processed the video")
                time.sleep(3)
                meta = httpx.get(f"{BASE}/v1beta/{name}", headers=self._headers(), timeout=30).json()
            prompt = ("You are a teaching assistant. Summarize this lecture video for students who missed it. "
                      "Give a title, a 3 to 5 sentence summary, and 4 to 6 bullet points of the main topics. "
                      "Keep it under 250 words.")
            remaining = max(30, deadline - time.monotonic())
            return self._generate([{"file_data": {"mime_type": "video/mp4", "file_uri": uri}},
                                   {"text": prompt}], remaining)
        except httpx.HTTPError as e:
            raise AiError(self._scrub(f"AI service problem: {type(e).__name__}"))
        finally:
            if name:
                try:
                    httpx.delete(f"{BASE}/v1beta/{name}", headers=self._headers(), timeout=30)
                except httpx.HTTPError:
                    pass

    def review_homework(self, pdf_path, dataset):
        def pdf_part(p):
            return {"inline_data": {"mime_type": "application/pdf",
                                    "data": base64.b64encode(p.read_bytes()).decode()}}

        prompt = ("You review one student's homework. The FIRST attached file is the student's own work. "
                  + (f"The other {len(dataset)} files are a dataset of other students' homework on the same assignment. "
                     if dataset else "There is no dataset of other work yet. ")
                  + "Write a review for the student with these sections: "
                    "1) Correctness and feedback on the student's work. "
                    "2) Anonymous comparison: how the work compares with the others (better, similar, weaker, and why)"
                  + (", without naming anyone. " if dataset else "; say that no comparison is possible yet. ")
                  + ("3) One short anonymous example excerpt of a solution done right from the dataset. " if dataset else "")
                  + "Strict privacy rules: never reveal any name, student number, or file name from any document; "
                    "refer only to 'another student'. Keep the whole review under 300 words.")
        parts = [{"text": prompt}, pdf_part(pdf_path)] + [pdf_part(p) for _, p in dataset]
        return self._generate(parts, self.review_timeout)
