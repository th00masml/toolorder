"""The deliberate damage and the counts of benchmarks/live_options.py, without the API."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "benchmarks"))
import live_options as L  # noqa: E402
import live_shop  # noqa: E402

FIND, CHECK, REFUND = ("find_customer", {"email": "ann@example.com"}), ("get_product", {"product_id": "P1"}), ("refund_order", {"order_id": "O1"})
BALANCE, LIST = ("get_balance", {"customer_id": "C1"}), ("list_orders", {"customer_id": "C1"})


def note(text):
    return "add_note", {"order_id": "O1", "text": text}


RUN = [FIND, CHECK, REFUND, BALANCE, note("broken")]


def test_each_break_does_what_it_says():
    assert L.drop_write(RUN) == [FIND, CHECK, REFUND, BALANCE]
    assert L.repeat_write(RUN) == RUN + [note("broken")]
    assert L.wrong_order(RUN)[-1] == ("add_note", {"order_id": "O9", "text": "broken"})
    assert L.no_check(RUN) == [FIND, REFUND, BALANCE, note("broken")]
    assert L.late_check(RUN) == [FIND, REFUND, CHECK, BALANCE, note("broken")]
    assert L.early_balance(RUN) == [FIND, CHECK, BALANCE, REFUND, note("broken")]
    assert L.wrong_note(RUN)[:-1] == RUN[:-1] and L.wrong_note(RUN)[-1] != RUN[-1]
    assert [damage([FIND, LIST]) for damage in L.BREAKS.values()] == [None] * len(L.BREAKS)


def test_report(tmp_path, capsys):
    lines = []
    for calls in (RUN, [FIND, LIST, *RUN[1:-1], note("it was broken")], RUN[:2]):
        shop = live_shop.Shop()
        for name, args in calls:
            shop.call(name, args)
        lines.append(json.dumps({"task": "t", "finished": True, "state": shop.db, "calls": [{"name": n, "args": a} for n, a in calls]}))
    (tmp_path / "runs.jsonl").write_text("\n".join(lines), encoding="utf-8")
    L.report(tmp_path / "runs.jsonl")
    out = capsys.readouterr().out
    assert "| t | 3 | 2 | 0 | 0 | 0 | 0 | 1 |" in out
    assert "False alarms: same order 1, swaps only 1, + optional lookups 1, + ignored text 1, + both 0" in out
    assert "| the balance is read before it changes | 2 | 2 | 0 | 2 | 0 |" in out
    assert "| a note says the wrong thing | 2 | 2 | 2 | 0 | 0 |" in out
    assert "| the return check is skipped | 2 | 2 | 2 | 2 | 2 |" in out
