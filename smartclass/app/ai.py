"""AI service behind one interface. FakeAiClient for tests and as the demo fallback; GeminiClient for real calls."""
import base64
import re
import time

import httpx

BASE = "https://generativelanguage.googleapis.com"


class AiError(Exception):
    pass


SEPARATOR = "===SIMILARITY==="


def split_review(text):
    """Split the AI answer into (student opinion, similarity note) at the separator line."""
    parts = re.split(rf"^[ \t]*{re.escape(SEPARATOR)}[ \t]*$", str(text), maxsplit=1, flags=re.M)
    if len(parts) != 2 or not parts[0].strip():
        raise AiError("the AI answer had the wrong shape")
    return parts[0].strip(), parts[1].strip()


class AiClient:
    def summarize_video(self, path) -> str:
        raise NotImplementedError

    def review_homework(self, pdf_path, comparison, questions_path=None):
        """comparison: list of (neutral_id, pdf_path). Returns (student_opinion, similarity_note)."""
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

    def review_homework(self, pdf_path, comparison, questions_path=None):
        self.calls.append(("review", str(pdf_path), [c[0] for c in comparison],
                           str(questions_path) if questions_path else None))
        if self.fail:
            raise AiError("the AI service is not available")
        return ("Review (demo)\nQuestion 1: the complexity is not stated. Hint: say how the cost grows.\n"
                "Question 2: no tests are shown. Hint: add a test for an empty input.",
                "The structure and length look different from the others.")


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

    def review_homework(self, pdf_path, comparison, questions_path=None):
        def pdf_part(p):
            return {"inline_data": {"mime_type": "application/pdf",
                                    "data": base64.b64encode(p.read_bytes()).decode()}}

        order = []
        if questions_path:
            order.append("The FIRST attached file is the assignment questions. The SECOND attached file is the "
                         "student's own work. ")
        else:
            order.append("The FIRST attached file is the student's own work (there is no questions file). ")
        order.append(f"The remaining {len(comparison)} files are other students' work and sample solutions on the "
                     "same assignment, for the similarity note only. " if comparison else
                     "There are no other works to compare with yet. ")
        prompt = ("You check one student's homework. " + "".join(order)
                  + "Write exactly two parts. First, the student opinion. Then a line containing exactly "
                    f"{SEPARATOR} and nothing else. Then the similarity note. "
                    "The student opinion says only what is wrong or missing, question by question, each with a short "
                    "hint. Never give a correct answer, never give a solution or an example excerpt, and never "
                    "compare the work with other students. Keep the opinion under 300 words. "
                    "The similarity note judges how similar the student's work is to the other works, in anonymous "
                    "terms, and says if it looks copied. Keep the note under 150 words. "
                    "Strict privacy rules: never reveal any name, student number, or file name from any document; "
                    "refer only to 'another student'.")
        parts = [{"text": prompt}]
        if questions_path:
            parts.append(pdf_part(questions_path))
        parts.append(pdf_part(pdf_path))
        parts += [pdf_part(p) for _, p in comparison]
        return split_review(self._generate(parts, self.review_timeout))
