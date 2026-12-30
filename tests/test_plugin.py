import json
import sys

import pytest

HEAD = """
import pytest
from toolorder import Effects
RULES = {"get": Effects(reads="o"), "set": Effects(writes="o"), "note": Effects()}
GET, SET, NOTE = ("get", {}), ("set", {}), ("note", {"text": "zażółć"})
"""


@pytest.fixture(autouse=True)
def no_bytecode(monkeypatch):
    """Two versions of a test file with the same length, written in one second, would share their bytecode."""
    monkeypatch.setattr(sys, "dont_write_bytecode", True)


def run(pytester, body, *args):
    pytester.makepyfile(test_a=HEAD + body)
    return pytester.runpytest("-p", "no:cacheprovider", *args)


def test_save_then_compare(pytester):
    body = "def test_x(check_run): check_run([{}], RULES)"
    result = run(pytester, body.format("GET, NOTE, SET"))
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*no saved run at*--toolorder-update*"])

    run(pytester, body.format("GET, NOTE, SET"), "--toolorder-update").assert_outcomes(passed=1)
    saved = pytester.path / "toolorder_baselines/test_a/test_x.json"
    assert json.loads(saved.read_text(encoding="utf-8"))[1] == {"name": "note", "args": {"text": "zażółć"}}

    before = saved.read_bytes()
    run(pytester, body.format("NOTE, GET, SET")).assert_outcomes(passed=1)
    result = run(pytester, body.format("NOTE, SET, GET"))
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*set()*", "*ran before get()*", "*both use o*"])
    run(pytester, body.format("GET, SET")).assert_outcomes(failed=1)
    assert saved.read_bytes() == before


def test_every_check_has_its_own_file(pytester):
    body = """
@pytest.mark.parametrize("p", ["a/b", "a?b"])
def test_x(check_run, p): check_run([(p, {})], RULES)
class TestA:
    def test_y(self, check_run):
        check_run([GET], RULES)
        check_run([SET], RULES, name="second")
class TestB:
    def test_y(self, check_run): check_run([NOTE], RULES)
"""
    run(pytester, body, "--toolorder-update").assert_outcomes(passed=4)
    assert len(list(pytester.path.glob("toolorder_baselines/test_a/*.json"))) == 5
    run(pytester, body).assert_outcomes(passed=4)


def test_two_unnamed_checks_are_an_error(pytester):
    body = "def test_x(check_run):\n    check_run([GET], RULES)\n    check_run([SET], RULES)"
    result = run(pytester, body, "--toolorder-update")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*give each call its own name=*"])
