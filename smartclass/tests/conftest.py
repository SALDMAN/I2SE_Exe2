import random
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.clock import FakeClock          # noqa: E402
from app.db import Database              # noqa: E402
from app.events import EventHub          # noqa: E402


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "test.db")
    yield d
    d.close()


@pytest.fixture
def clock():
    return FakeClock(datetime(2026, 11, 10, 9, 0, 0))   # a Tuesday


@pytest.fixture
def hub():
    return EventHub()


@pytest.fixture
def rng():
    return random.Random(42)
