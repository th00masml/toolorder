"""The live benchmark, run through the real Claude client with a scripted server instead of the API."""
import json
import sys
from pathlib import Path

import httpx2 as httpx
import pytest
from anthropic import Anthropic

sys.path.insert(0, str(Path(__file__).parents[1] / "benchmarks"))
import live_shop  # noqa: E402

FIND, ORDER, PRODUCT = ("find_customer", {"email": "ann@example.com"}), ("get_order", {"order_id": "O1"}), ("get_product", {"product_id": "P1"})
REFUND, BALANCE = ("refund_order", {"order_id": "O1"}), ("get_balance", {"customer_id": "C1"})
SCRIPTS = [[[FIND, ORDER], [PRODUCT], [REFUND], [BALANCE]],
           [[ORDER, FIND], [PRODUCT], [REFUND, BALANCE]],  # harmless
           [[FIND, ORDER], [PRODUCT], [BALANCE, REFUND]]]  # the balance is read too early


def client(scripts, requests):
    left, turns = iter(scripts), []

    def answer(request):
        body = json.loads(request.content)
        requests.append(body)
        if len(body["messages"]) == 1:
            turns[:] = next(left)
        calls = turns.pop(0) if turns else []
        content = [{"type": "thinking", "thinking": "", "signature": "x"}]
        content += [{"type": "tool_use", "id": f"c{i}", "name": n, "input": a} for i, (n, a) in enumerate(calls)]
        if not calls:
            content.append({"type": "text", "text": "done"})
        return httpx.Response(200, json={
            "id": "msg", "type": "message", "role": "assistant", "model": body["model"], "content": content,
            "stop_reason": "tool_use" if calls else "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 1000, "output_tokens": 100}})

    return Anthropic(api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(answer)))


@pytest.fixture
def one_task(monkeypatch):
    monkeypatch.setattr(live_shop, "TASKS", {"refund": live_shop.TASKS["refund"]})
    monkeypatch.setattr(live_shop, "ThreadPoolExecutor", lambda n: __import__("concurrent.futures").futures.ThreadPoolExecutor(1))


def test_collect_and_report(one_task, tmp_path, capsys):
    requests = []
    live_shop.collect(client(SCRIPTS, requests), 3, 1.0, tmp_path / "runs.jsonl")
    live_shop.report(tmp_path / "runs.jsonl")
    out = capsys.readouterr().out
    # 13 requests of 1000 input and 100 output tokens
    assert "3 runs, 0.0019 USD" in out
    assert "| refund | 0 | 3 | 0 | 1 | 2 | 0 | 0 |" in out
    assert "(must be 0): 0" in out and "2 had a different state or reply, 0 did not" in out
    sent = requests[1]["messages"][1:]
    assert [[b["type"] for b in m["content"]] for m in sent] == [["thinking", "tool_use", "tool_use"], ["tool_result"] * 2]


def test_the_limit_stops_before_the_request(one_task, tmp_path):
    requests = []
    with pytest.raises(SystemExit, match="limit"):
        live_shop.collect(client(SCRIPTS * 9, requests), 27, 0.004, tmp_path / "runs.jsonl")
    assert 1 <= len(requests) < 27


def test_a_refused_first_request_leaves_no_file(one_task, tmp_path):
    refuse = httpx.MockTransport(lambda request: httpx.Response(429, json={"type": "error", "error": {"type": "x", "message": "no credits"}}))
    broke = Anthropic(api_key="test", max_retries=0, http_client=httpx.Client(transport=refuse))
    with pytest.raises(Exception, match="no credits"):
        live_shop.collect(broke, 2, 1.0, tmp_path / "runs.jsonl")
    assert not (tmp_path / "runs.jsonl").exists()


@pytest.mark.parametrize("a", list(live_shop.TOOLS))
@pytest.mark.parametrize("b", list(live_shop.TOOLS))
def test_rules_match_the_tools(a, b):
    """Any two calls that may swap give the same state and replies in both orders."""
    values = {"email": ["ann@example.com"], "customer_id": ["C1", "C2"], "order_id": ["O1", "O2", "O4"],
              "product_id": ["P1"], "address": ["x"], "text": ["t"]}
    for i in range(3):
        for j in range(3):
            x, y = ((n, {p: values[p][k % len(values[p])] for p in live_shop.TOOLS[n][1]}) for n, k in ((a, i), (b, j)))
            if x != y and live_shop.compare([x, y], [y, x], live_shop.RULES):
                seen = []
                for order in ((x, y), (y, x)):
                    shop = live_shop.Shop()
                    replies = {repr(c): shop.call(*c) for c in order}
                    seen.append((replies, shop.db))
                assert seen[0] == seen[1], (x, y)
