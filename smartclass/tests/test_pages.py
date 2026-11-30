import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_api import AUTH, env, register, setup_course  # noqa: F401

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"


def test_pages_are_served(env):  # noqa: F811
    cid = setup_course(env)
    assert env.client.get(f"/course/{cid}").status_code == 200
    assert env.client.get("/lecturer").status_code == 401
    r = env.client.get("/lecturer", auth=AUTH)
    assert r.status_code == 200
    assert 'name="deadline"' in r.text and 'type="file"' in r.text


def test_student_script_uses_the_new_homework_api(env):  # noqa: F811
    js = env.client.get("/static/student.js").text
    assert "/api/assignments/" in js and "/questions" in js and "/api/submissions/" in js
    assert "add_to_dataset" not in js
    assert "similarity" not in js.lower()


def test_lecturer_script_uses_the_new_homework_api(env):  # noqa: F811
    js = env.client.get("/static/lecturer.js").text
    assert "/recheck" in js and "/grade" in js and "/api/lecturer/submissions/" in js
    assert "Similarity note (only you see this)" in js


@pytest.mark.parametrize("path", sorted(STATIC.glob("*.js")), ids=lambda p: p.name)
def test_static_js_has_valid_syntax(path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    r = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
