"""Reject oversize or unauthenticated uploads before the request body is read.

FastAPI parses a whole multipart body before it checks cookies or passwords, so a limit inside the route
runs too late. This ASGI middleware looks at the headers first and counts the bytes it passes on."""
import re
from json import dumps

MB = 1024 * 1024
_PDF = re.compile(r"^/api/(assignments/[^/]+/submit|lecturer/assignments/[^/]+/dataset|lecturer/courses/[^/]+/assignments|lecturer/assignments/[^/]+)$")
_VIDEO = re.compile(r"^/api/lecturer/sessions/[^/]+/video$")


def cap_for(path, settings):
    """Largest body (bytes) allowed for this upload path, or None when the path is not a capped upload."""
    if _PDF.match(path):
        return (settings.max_pdf_mb + 1) * MB
    if _VIDEO.match(path):
        return (settings.max_video_mb + 1) * MB
    return None


class UploadLimits:
    def __init__(self, app, get_settings):
        self.app = app
        self.get_settings = get_settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            return await self.app(scope, receive, send)
        path = scope["path"]
        cap = cap_for(path, self.get_settings())
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        # authentication first, so that anonymous callers cannot make the server read a body
        if path.startswith("/api/lecturer/") and "authorization" not in headers:
            return await self._reject(send, 401, "authentication required", {"www-authenticate": "Basic"})
        if cap is None:
            return await self.app(scope, receive, send)
        length = headers.get("content-length")
        if length is not None and (not length.isdigit() or int(length) > cap):
            return await self._reject(send, 413, "the upload is too large")

        seen = 0
        too_big = False
        started = False

        async def counted():
            nonlocal seen, too_big
            if too_big:
                return {"type": "http.disconnect"}
            msg = await receive()
            if msg["type"] == "http.request":
                seen += len(msg.get("body", b""))
                if seen > cap:
                    too_big = True
                    return {"type": "http.disconnect"}
            return msg

        async def guarded_send(msg):
            nonlocal started
            if not too_big:
                started = True
                await send(msg)

        try:
            await self.app(scope, counted, guarded_send)
        except Exception:
            if not too_big:
                raise
        if too_big and not started:
            await self._reject(send, 413, "the upload is too large")

    @staticmethod
    async def _reject(send, status, detail, extra=None):
        body = dumps({"detail": detail}).encode()
        headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
        headers += [(k.encode(), v.encode()) for k, v in (extra or {}).items()]
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})
