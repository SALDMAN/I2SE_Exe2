import asyncio

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

router = APIRouter()


def svc_of(request: Request):
    return request.app.state.svc


def current_student(request: Request):
    s = svc_of(request).courses.student_from_cookies(request.cookies.get("dt"), request.cookies.get("lid"))
    if not s:
        raise HTTPException(401, "not_registered")
    return s


def _https(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"


@router.get("/student")
def student_page(request: Request):
    return request.app.state.templates.TemplateResponse(request, "student.html", {})


@router.post("/api/register")
def register(request: Request, student_number: str = Form("")):
    svc = svc_of(request)
    result, token, login = svc.courses.register_device(student_number, request.cookies.get("dt"))
    if result == "unknown":
        return JSONResponse({"result": "unknown",
                             "detail": "This student number is not on a course list. Ask your lecturer."},
                            status_code=404)
    if result == "needs_approval":
        return JSONResponse({"result": "needs_approval",
                             "detail": "This number is already registered on another device. "
                                       "Ask your lecturer to approve a new device."}, status_code=409)
    resp = JSONResponse({"result": result})
    for name, value in (("dt", token), ("lid", login)):
        resp.set_cookie(name, value, httponly=True, secure=_https(request), samesite="lax", max_age=365 * 86400)
    return resp


@router.get("/api/state")
def state(request: Request, student=Depends(current_student)):
    svc = svc_of(request)
    courses = svc.courses.courses_of(student["id"])
    for c in courses:
        c["session_open"] = svc.att.open_session(c["id"]) is not None
    return {
        "student": {"name": student["name"], "number": student["student_number"]},
        "courses": courses,
        "checks": svc.att.student_checks(student),
        "polls": svc.polls.student_view(student),
        "popups": svc.comments.active_popups(student),
        "lectures": [{"course_id": c["id"], "items": svc.summaries.list_for_student(student, c["id"])}
                     for c in courses],
        "homework": svc.homework.assignments_for_student(student),
        "history": svc.att.student_history(student),
    }


class Respond(BaseModel):
    lat: float | None = None
    lng: float | None = None


@router.post("/api/spot-checks/{check_id}/respond")
def respond(check_id: int, body: Respond, request: Request, student=Depends(current_student)):
    svc = svc_of(request)
    if body.lat is not None and body.lng is not None:
        return svc.att.answer_by_location(student, check_id, body.lat, body.lng)
    return svc.att.answer_by_tap(student, check_id)


class Vote(BaseModel):
    option_id: int


@router.post("/api/polls/{poll_id}/vote")
def vote(poll_id: int, body: Vote, request: Request, student=Depends(current_student)):
    return svc_of(request).polls.vote(student, poll_id, body.option_id)


class CommentIn(BaseModel):
    course_id: int
    text: str


@router.post("/api/comments")
def send_comment(body: CommentIn, request: Request, student=Depends(current_student)):
    svc_of(request).comments.send(student, body.course_id, body.text)
    return {"result": "sent"}


@router.get("/api/recordings/{summary_id}")
def recording(summary_id: int, request: Request, student=Depends(current_student)):
    path = svc_of(request).summaries.recording_path(summary_id, student)
    if not path.exists():
        raise LookupError("the recording file is missing")
    return FileResponse(path, media_type="video/mp4", filename=f"lecture-{summary_id}.mp4")


@router.post("/api/assignments/{assignment_id}/submit", status_code=202)
def submit_homework(assignment_id: int, request: Request, file: UploadFile = File(...),
                    add_to_dataset: bool = Form(False), student=Depends(current_student)):
    sid = svc_of(request).homework.submit(student, assignment_id, file.file, add_to_dataset)
    return {"submission_id": sid, "status": "pending"}


@router.get("/api/events")
async def student_events(request: Request, student=Depends(current_student)):
    svc = svc_of(request)
    audiences = [f"course:{c['id']}" for c in svc.courses.courses_of(student["id"])]
    q = svc.hub.subscribe(audiences)

    async def gen():
        try:
            yield {"event": "hello", "data": "{}"}
            while True:
                if await request.is_disconnected():
                    break
                try:
                    yield await asyncio.wait_for(q.get(), 15)
                except asyncio.TimeoutError:
                    continue
        finally:
            svc.hub.unsubscribe(audiences, q)

    return EventSourceResponse(gen(), ping=15)
