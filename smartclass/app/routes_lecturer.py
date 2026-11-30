import asyncio
import secrets

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, StrictFloat
from sse_starlette.sse import EventSourceResponse

from . import csvio

MAX_IMPORT_BYTES = 2 * 1024 * 1024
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
    online_url: str = ""


@router.get("/api/lecturer/courses")
def courses(request: Request):
    svc = svc_of(request)
    out = svc.courses.list_courses()
    for c in out:
        c["open_session"] = (dict(s) if (s := svc.att.open_session(c["id"])) else None)
    return out


@router.post("/api/lecturer/courses")
def create_course(body: CourseIn, request: Request):
    return {"id": svc_of(request).courses.create_course(body.name, body.m, body.n, body.window_seconds,
                                                        body.online_url)}


class OnlineLinkIn(BaseModel):
    online_url: str


@router.post("/api/lecturer/courses/{course_id}/online-link")
def set_online_link(course_id: int, body: OnlineLinkIn, request: Request):
    svc_of(request).courses.set_online_url(course_id, body.online_url)
    return {"result": "ok"}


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
    """Students from pasted text, a CSV file or an Excel (.xlsx) file (the same field accepts both file kinds)."""
    courses = svc_of(request).courses
    if csv_file is not None and csv_file.filename:
        raw = csv_file.file.read(MAX_IMPORT_BYTES + 1)
        if len(raw) > MAX_IMPORT_BYTES:
            raise HTTPException(413, "The student file is too large (2 MB at most).")
        if raw[:2] == b"PK" or csv_file.filename.lower().endswith(".xlsx"):    # an .xlsx is a zip file
            return {"imported": courses.import_rows(course_id, csvio.parse_students_xlsx(raw))}
        return {"imported": courses.import_students(course_id, raw.decode("utf-8-sig", errors="replace"))}
    return {"imported": courses.import_students(course_id, csv_text)}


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


@router.post("/api/lecturer/sessions/{session_id}/students/{student_id}/reset-choice")
def reset_choice(session_id: int, student_id: int, request: Request):
    svc_of(request).att.reset_choice(session_id, student_id)
    return {"result": "ok"}


def _csv(data: bytes, name: str):
    return Response(data, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/api/lecturer/sessions/{session_id}/export.csv")
def export_session(session_id: int, request: Request):
    return _csv(svc_of(request).att.export_session(session_id), f"attendance-session-{session_id}.csv")


@router.get("/api/lecturer/courses/{course_id}/export.xlsx")
def export_course(course_id: int, request: Request):
    return Response(svc_of(request).att.export_course_xlsx(course_id),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="attendance-course-{course_id}.xlsx"'})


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
@router.post("/api/lecturer/courses/{course_id}/assignments")
def create_assignment(course_id: int, request: Request, title: str = Form(""), deadline: str = Form(""),
                      file: UploadFile = File(None)):
    file = file if file and file.filename else None             # some browsers send an empty part
    return {"id": svc_of(request).homework.create_assignment(course_id, title, file.file if file else None, deadline)}


@router.post("/api/lecturer/assignments/{assignment_id}")
def update_assignment(assignment_id: int, request: Request, title: str = Form(None), deadline: str = Form(None),
                      file: UploadFile = File(None)):
    file = file if file and file.filename else None
    svc_of(request).homework.update_assignment(assignment_id, title or None, file.file if file else None,
                                               deadline or None)
    return {"result": "updated"}


@router.get("/api/lecturer/assignments/{assignment_id}/questions")
def lecturer_questions(assignment_id: int, request: Request):
    path = svc_of(request).homework.questions_path(assignment_id)
    if not path.exists():
        raise LookupError("the questions file is missing")
    return FileResponse(path, media_type="application/pdf", filename=f"questions-{assignment_id}.pdf")


@router.get("/api/lecturer/assignments/{assignment_id}/students/{student_id}")
def student_work(assignment_id: int, student_id: int, request: Request):
    return svc_of(request).homework.student_work(assignment_id, student_id)


@router.post("/api/lecturer/assignments/{assignment_id}/dataset", status_code=201)
def add_dataset(assignment_id: int, request: Request, file: UploadFile = File(...)):
    return {"neutral_id": svc_of(request).homework.add_dataset_document(assignment_id, file.file, "sample")}


@router.get("/api/lecturer/courses/{course_id}/homework")
def homework(course_id: int, request: Request):
    return svc_of(request).homework.assignments_for_lecturer(course_id)


class GradeIn(BaseModel):
    grade: StrictFloat
    comment: str = ""
    submission_id: int | None = None


@router.put("/api/lecturer/assignments/{assignment_id}/students/{student_id}/grade")
def set_grade(assignment_id: int, student_id: int, body: GradeIn, request: Request):
    svc_of(request).homework.set_grade(assignment_id, student_id, body.grade, body.comment, body.submission_id)
    return {"result": "saved"}


@router.get("/api/lecturer/submissions/{submission_id}/file")
def lecturer_submission_file(submission_id: int, request: Request):
    path, version = svc_of(request).homework.submission_file(submission_id)
    if not path.exists():
        raise LookupError("the homework file is missing")
    return FileResponse(path, media_type="application/pdf", filename=f"homework-v{version}.pdf")


@router.post("/api/lecturer/submissions/{submission_id}/retry")
def retry_submission(submission_id: int, request: Request):
    svc_of(request).homework.retry(submission_id)
    return {"result": "pending"}


@router.post("/api/lecturer/submissions/{submission_id}/recheck")
def recheck_submission(submission_id: int, request: Request):
    svc_of(request).homework.recheck(submission_id)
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
