"""pytest plugin: compare a run with one saved next to the test."""
import json
import re
from hashlib import sha256

import pytest

from .compare import assert_equivalent
from .runs import tool_calls


def pytest_addoption(parser):
    parser.getgroup("toolorder").addoption(
        "--toolorder-update", action="store_true", help="save the current agent runs as the baselines")


@pytest.fixture
def check_run(request):
    """check_run(run, rules, name="") compares a run with the test's saved baseline."""
    used = set()

    def check(run, rules, name=""):
        __tracebackhide__ = True
        # The hash keeps apart tests whose names differ only in characters a file name cannot hold.
        test = request.node.nodeid.split("::", 1)[1] + (f"-{name}" if name else "")
        safe = re.sub(r"[^\w.-]+", "_", test)[:80]
        if safe != test:
            safe += "-" + sha256(test.encode()).hexdigest()[:8]
        path = request.path.parent / "toolorder_baselines" / request.path.stem / f"{safe}.json"
        if path in used:
            raise ValueError("check_run was called twice in one test; give each call its own name=")
        used.add(path)
        calls = tool_calls(run)
        if request.config.getoption("--toolorder-update"):
            path.parent.mkdir(parents=True, exist_ok=True)
            saved = [{"name": c.name, "args": c.args} for c in calls]
            path.write_text(json.dumps(saved, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        elif not path.exists():
            pytest.fail(f"no saved run at {path}; check the agent's run, then save it with --toolorder-update",
                        pytrace=False)
        else:
            assert_equivalent(json.loads(path.read_text(encoding="utf-8")), calls, rules)

    return check
