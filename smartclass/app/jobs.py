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
                    files = self.homework.files
                    text = self.ai.review_homework(files.path_of(job["pdf_path"]),
                                                   self.homework.dataset_for(job["assignment_id"]))
                    self.homework.mark_done(job["id"], self.homework.redact(text))
                except Exception as e:
                    self.homework.mark_failed(job["id"], e if isinstance(e, AiError) else f"unexpected error: {e}")
                done += 1
        finally:
            self._lock.release()
        return done
