import asyncio
import logging
import os
import random
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .ai import FakeAiClient, GeminiClient
from .attendance import AttendanceService
from .clock import Clock
from .comments import CommentService
from .courses import CourseService
from .db import Database
from .events import EventHub
from .files import FileService
from .homework import HomeworkService
from .jobs import AiJobRunner
from .limits import UploadLimits
from .polls import PollService
from .scheduler import Scheduler
from .summaries import SummaryService

HERE = Path(__file__).parent


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("SMARTCLASS_DATA", "data")))
    admin_user: str = field(default_factory=lambda: os.environ.get("ADMIN_USER", "lecturer"))
    admin_password: str = field(default_factory=lambda: os.environ.get("ADMIN_PASSWORD", "demo"))
    gemini_key: str = field(default_factory=lambda: os.environ.get("GEMINI_API_KEY", ""))
    gemini_model: str = field(default_factory=lambda: os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    ai_mode: str = field(default_factory=lambda: os.environ.get("AI_MODE", "auto"))   # auto | fake | gemini
    max_pdf_mb: int = 20
    max_video_mb: int = 500


class Services:
    pass


def build_services(settings, clock=None, ai=None, rng=None):
    s = Services()
    settings.data_dir = Path(settings.data_dir)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    s.settings = settings
    s.clock = clock or Clock()
    s.hub = EventHub()
    s.db = Database(settings.data_dir / "smartclass.db")
    s.files = FileService(settings.data_dir / "uploads", settings.max_pdf_mb * 1024 * 1024,
                          settings.max_video_mb * 1024 * 1024)
    if ai is None:
        if settings.ai_mode == "gemini" or (settings.ai_mode == "auto" and settings.gemini_key):
            ai = GeminiClient(settings.gemini_key, settings.gemini_model)
        else:
            ai = FakeAiClient()
    s.ai = ai
    s.courses = CourseService(s.db, s.clock)
    s.att = AttendanceService(s.db, s.clock, s.hub, rng or random.SystemRandom())
    s.polls = PollService(s.db, s.clock, s.hub)
    s.comments = CommentService(s.db, s.clock, s.hub)
    s.summaries = SummaryService(s.db, s.clock, s.files, s.hub)
    s.homework = HomeworkService(s.db, s.clock, s.files, s.hub)
    s.runner = AiJobRunner(ai, s.summaries, s.homework)
    s.scheduler = Scheduler(s.clock, s.att, s.polls, s.runner)
    return s


def create_app(settings=None, clock=None, ai=None, rng=None, run_scheduler=True):
    svc = build_services(settings or Settings(), clock, ai, rng)

    @asynccontextmanager
    async def lifespan(app):
        svc.hub.attach_loop(asyncio.get_running_loop())
        svc.runner.recover()
        task = asyncio.create_task(svc.scheduler.run_forever()) if run_scheduler else None
        yield
        if task:
            task.cancel()
        svc.db.close()

    app = FastAPI(title="Smart Classroom", lifespan=lifespan)
    app.state.svc = svc
    app.add_middleware(UploadLimits, get_settings=lambda: svc.settings)
    app.state.templates = Jinja2Templates(directory=str(HERE / "templates"))
    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")

    @app.exception_handler(ValueError)
    async def _bad(request: Request, exc: ValueError):
        if isinstance(exc, UnicodeError):          # not a message meant for people: log where it came from
            logging.getLogger("uvicorn.error").error(
                "text decoding error on %s %s", request.method, request.url.path, exc_info=exc)
            return JSONResponse({"detail": "The server could not read the upload as text. "
                                           "It was logged; please tell the developer."}, status_code=400)
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(PermissionError)
    async def _forbidden(request: Request, exc: PermissionError):
        return JSONResponse({"detail": str(exc) or "not allowed"}, status_code=403)

    @app.exception_handler(LookupError)
    async def _missing(request: Request, exc: LookupError):
        return JSONResponse({"detail": str(exc) or "not found"}, status_code=404)

    from . import routes_lecturer, routes_student
    app.include_router(routes_student.router)
    app.include_router(routes_lecturer.router)

    @app.get("/")
    def home(request: Request):
        return app.state.templates.TemplateResponse(request, "home.html", {})

    @app.get("/health")
    def health():
        return {"ok": True}

    return app
