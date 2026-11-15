import asyncio
import secrets

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

basic = HTTPBasic(realm="Smart Classroom lecturer")


def lecturer(request: Request, creds: HTTPBasicCredentials = Depends(basic)):
    s = request.app.state.svc.settings
    ok_user = secrets.compare_digest(creds.username.encode(), s.admin_user.encode())
    ok_pass = secrets.compare_digest(creds.password.encode(), s.admin_password.encode())
    if not (ok_user and ok_pass):
        raise HTTPException(401, "wrong username or password", headers={"WWW-Authenticate": "Basic"})
    return True


router = APIRouter(dependencies=[Depends(lecturer)])


def svc_of(request: Request):
    return request.app.state.svc


@router.get("/lecturer")
def lecturer_page(request: Request):
    return request.app.state.templates.TemplateResponse(request, "lecturer.html", {})


# ---- courses, lectures, students ---------------------------------------------------------------
class CourseIn(BaseModel):
    name: str
    m: int = 4
    n: int = 3
    window_seconds: int = 60


@router.get("/api/lecturer/courses")
def courses(request: Request):
    svc = svc_of(request)
    out = svc.courses.list_courses()
    for c in out:
        c["open_session"] = (dict(s) if (s := svc.att.open_session(c["id"])) else None)
    return out


@router.post("/api/lecturer/courses")
def create_course(body: CourseIn, request: Request):
    return {"id": svc_of(request).courses.create_course(body.name, body.m, body.n, body.window_seconds)}


class LectureIn(BaseModel):
    weekday: int
    start_time: str
    end_time: str
    lat: float | None = None
    lng: float | None = None
    radius_m: float | None = None


@router.post("/api/lecturer/courses/{course_id}/lectures")
def add_lecture(course_id: int, body: LectureIn, request: Request):
    return {"id": svc_of(request).courses.add_lecture(course_id, body.weekday, body.start_time, body.end_time,
                                                      body.lat, body.lng, body.radius_m)}


@router.post("/api/lecturer/courses/{course_id}/students")
def import_students(course_id: int, request: Request, csv_file: UploadFile | None = File(None),
                    csv_text: str = Form("")):
    text = csv_text
    if csv_file is not None and csv_file.filename:
        raw = csv_file.file.read(2 * 1024 * 1024)
        text = raw.decode("utf-8-sig", errors="replace")
    return {"imported": svc_of(request).courses.import_students(course_id, text)}


@router.get("/api/lecturer/courses/{course_id}/students")
def students(course_id: int, request: Request):
    svc = svc_of(request)
    pct = svc.att.course_percentages(course_id)
    rows = svc.courses.list_students(course_id)
    for r in rows:
        r["attendance_pct"] = pct.get(r["id"])
    return rows


@router.post("/api/lecturer/students/{student_id}/approve-device")
def approve_device(student_id: int, request: Request):
    svc_of(request).courses.approve_new_device(student_id)
    return {"result": "ok"}


# ---- sessions and attendance ----------------------------------------------------------------------------
class StartNow(BaseModel):
    minutes: int = 10
    slot_id: int | None = None


@router.post("/api/lecturer/courses/{course_id}/start-now")
def start_now(course_id: int, body: StartNow, request: Request):
    return {"session_id": svc_of(request).att.start_now(course_id, body.minutes, body.slot_id)}


@router.get("/api/lecturer/courses/{course_id}/sessions")
def sessions(course_id: int, request: Request):
    return svc_of(request).att.sessions_of_course(course_id)


@router.get("/api/lecturer/sessions/{session_id}/attendance")
def attendance(session_id: int, request: Request):
    return svc_of(request).att.session_table(session_id)


@router.post("/api/lecturer/sessions/{session_id}/cancel")
def cancel(session_id: int, request: Request):
    svc_of(request).att.cancel_session(session_id)
    return {"result": "cancelled"}


@router.post("/api/lecturer/sessions/{session_id}/end")
def end(session_id: int, request: Request):
    svc_of(request).att.end_session_now(session_id)
    return {"result": "closed"}


class OverrideIn(BaseModel):
    student_id: int
    status: str
    reason: str


@router.post("/api/lecturer/sessions/{session_id}/override")
def override(session_id: int, body: OverrideIn, request: Request):
    svc_of(request).att.override_status(session_id, body.student_id, body.status, body.reason)
    return {"result": "ok"}


def _csv(data: bytes, name: str):
    return Response(data, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/api/lecturer/sessions/{session_id}/export.csv")
def export_session(session_id: int, request: Request):
    return _csv(svc_of(request).att.export_session(session_id), f"attendance-session-{session_id}.csv")


@router.get("/api/lecturer/courses/{course_id}/export.csv")
def export_course(course_id: int, request: Request):
    return _csv(svc_of(request).att.export_course(course_id), f"attendance-course-{course_id}.csv")


# ---- comments ------------------------------------------------------------------------------------------------------
@router.get("/api/lecturer/courses/{course_id}/comments")
def comments(course_id: int, request: Request):
    return svc_of(request).comments.list(course_id)


@router.post("/api/lecturer/comments/{comment_id}/popup")
def popup(comment_id: int, request: Request):
    svc_of(request).comments.pop_up(comment_id)
    return {"result": "shown"}


@router.post("/api/lecturer/comments/{comment_id}/dismiss")
def dismiss(comment_id: int, request: Request):
    svc_of(request).comments.dismiss(comment_id)
    return {"result": "dismissed"}


# ---- polls and quizzes ---------------------------------------------------------------------------------------
class PollIn(BaseModel):
    question: str
    options: list[str]
    correct_index: int | None = None


@router.post("/api/lecturer/courses/{course_id}/polls")
def create_poll(course_id: int, body: PollIn, request: Request):
    return {"id": svc_of(request).polls.create_poll(course_id, body.question, body.options, body.correct_index)}


@router.get("/api/lecturer/courses/{course_id}/polls")
def polls(course_id: int, request: Request):
    return svc_of(request).polls.lecturer_view(course_id)


@router.post("/api/lecturer/polls/{poll_id}/close")
def close_poll(poll_id: int, request: Request):
    svc_of(request).polls.close_poll(poll_id)
    return {"result": "closed"}


# ---- lecture summaries ------------------------------------------------------------------------------------------------
@router.post("/api/lecturer/sessions/{session_id}/video", status_code=202)
def upload_video(session_id: int, request: Request, file: UploadFile = File(...)):
    sid = svc_of(request).summaries.upload_video(session_id, file.file)
    return {"summary_id": sid, "status": "pending"}


@router.get("/api/lecturer/courses/{course_id}/summaries")
def summaries(course_id: int, request: Request):
    return svc_of(request).summaries.list_for_lecturer(course_id)


@router.post("/api/lecturer/summaries/{summary_id}/retry")
def retry_summary(summary_id: int, request: Request):
    svc_of(request).summaries.retry(summary_id)
    return {"result": "pending"}


@router.get("/api/lecturer/recordings/{summary_id}")
def lecturer_recording(summary_id: int, request: Request):
    path = svc_of(request).summaries.recording_path(summary_id)
    if not path.exists():
        raise LookupError("the recording file is missing")
    return FileResponse(path, media_type="video/mp4", filename=f"lecture-{summary_id}.mp4")


# ---- homework -------------------------------------------------------------------------------------------------------------
class AssignmentIn(BaseModel):
    title: str


@router.post("/api/lecturer/courses/{course_id}/assignments")
def create_assignment(course_id: int, body: AssignmentIn, request: Request):
    return {"id": svc_of(request).homework.create_assignment(course_id, body.title)}


@router.post("/api/lecturer/assignments/{assignment_id}/dataset", status_code=201)
def add_dataset(assignment_id: int, request: Request, file: UploadFile = File(...)):
    return {"neutral_id": svc_of(request).homework.add_dataset_document(assignment_id, file.file, "sample")}


@router.get("/api/lecturer/courses/{course_id}/homework")
def homework(course_id: int, request: Request):
    return svc_of(request).homework.assignments_for_lecturer(course_id)


@router.post("/api/lecturer/submissions/{submission_id}/retry")
def retry_submission(submission_id: int, request: Request):
    svc_of(request).homework.retry(submission_id)
    return {"result": "pending"}


# ---- live updates ------------------------------------------------------------------------------------------------------------
@router.get("/api/lecturer/events")
async def lecturer_events(request: Request):
    hub = svc_of(request).hub
    q = hub.subscribe(["lecturer"])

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
            hub.unsubscribe(["lecturer"], q)

    return EventSourceResponse(gen(), ping=15)
