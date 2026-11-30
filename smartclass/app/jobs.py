import threading

from .ai import AiError


class AiJobRunner:
    """Runs pending summaries and reviews. State lives in the database, so a restart loses nothing."""

    def __init__(self, ai, summaries, homework):
        self.ai = ai
        self.summaries = summaries
        self.homework = homework
        self._lock = threading.Lock()

    def recover(self):
        self.summaries.reset_running()
        self.homework.reset_running()

    def run_pending(self):
        """Returns how many jobs were processed. Only one run at a time."""
        if not self._lock.acquire(blocking=False):
            return 0
        done = 0
        try:
            while True:
                job = self.summaries.claim_next()
                if not job:
                    break
                try:
                    path = self.summaries.files.path_of(job["video_path"])
                    self.summaries.mark_done(job["id"], self.ai.summarize_video(path))
                except Exception as e:                    # AI errors, missing file, anything
                    self.summaries.mark_failed(job["id"], e if isinstance(e, AiError) else f"unexpected error: {e}")
                done += 1
            while True:
                job = self.homework.claim_next()
                if not job:
                    break
                try:
                    hw = self.homework
                    try:
                        questions = hw.questions_path(job["assignment_id"])
                    except LookupError:
                        questions = None
                    comparison = hw.comparison_for(job["id"])
                    own = hw.files.path_of(job["pdf_path"])
                    needed = own.stat().st_size + (questions.stat().st_size if questions else 0)
                    if needed > hw.MAX_COMPARE_BYTES:         # one AI request cannot carry more
                        raise AiError("the questions file and the student's work are too large for the AI check "
                                      f"({hw.MAX_COMPARE_BYTES // (1024 * 1024)} MB in total)")
                    review, similarity = self.ai.review_homework(hw.files.path_of(job["pdf_path"]),
                                                                 comparison, questions)
                    n = len(comparison)
                    note = f"Compared with {n} work{'s' if n != 1 else ''}. " + hw.redact(similarity)
                    hw.mark_done(job["id"], hw.redact(review), note)
                except Exception as e:
                    self.homework.mark_failed(job["id"], e if isinstance(e, AiError) else f"unexpected error: {e}")
                done += 1
        finally:
            self._lock.release()
        return done
