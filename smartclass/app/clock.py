from datetime import datetime, timedelta

FMT = "%Y-%m-%dT%H:%M:%S"


def to_str(dt: datetime) -> str:
    return dt.strftime(FMT)


def from_str(s: str) -> datetime:
    return datetime.strptime(s, FMT)


class Clock:
    def now(self) -> datetime:
        return datetime.now().replace(microsecond=0)


class FakeClock(Clock):
    def __init__(self, start: datetime):
        self._t = start

    def now(self) -> datetime:
        return self._t

    def set(self, t: datetime):
        self._t = t

    def advance(self, seconds: float):
        self._t = self._t + timedelta(seconds=seconds)
