import asyncio
import logging

log = logging.getLogger("smartclass.scheduler")


class Scheduler:
    """Wakes once a second and does what is due. All state is read from the database."""

    def __init__(self, clock, attendance, polls, runner):
        self.clock = clock
        self.attendance = attendance
        self.polls = polls
        self.runner = runner

    def tick(self, run_ai=True):
        now = self.clock.now()
        self.attendance.open_due_sessions(now)
        self.attendance.update_spot_checks(now)
        self.attendance.close_due_sessions(now)
        self.polls.close_ended_polls(now)
        if run_ai:
            self.runner.run_pending()

    async def run_forever(self):
        ai_task = None
        while True:
            try:
                await asyncio.to_thread(self.tick, False)
                if ai_task is None or ai_task.done():
                    ai_task = asyncio.create_task(asyncio.to_thread(self.runner.run_pending))
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("scheduler tick failed")      # one bad tick must not stop the loop
            await asyncio.sleep(1)
