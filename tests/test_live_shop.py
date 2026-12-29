"""The live benchmark, run through the real OpenAI client with a scripted server instead of the API."""
import json
import sys
from pathlib import Path

import httpx
import pytest
from openai import OpenAI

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
        if len(body["input"]) == 1:
            turns[:] = next(left)
        calls = turns.pop(0) if turns else []
        output = [{"type": "reasoning", "id": "r", "summary": [], "encrypted_content": "x"}]
        output += [{"type": "function_call", "id": f"f{i}", "call_id": f"c{i}", "name": n, "arguments": json.dumps(a),
                    "status": "completed"} for i, (n, a) in enumerate(calls)]
        if not calls:
            output.append({"type": "message", "id": "m", "role": "assistant", "status": "completed",
                           "content": [{"type": "output_text", "text": "done", "annotations": []}]})
        return httpx.Response(200, json={
            "id": "resp", "object": "response", "created_at": 0, "model": body["model"], "status": "completed",
            "output": output, "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
            "usage": {"input_tokens": 1000, "input_tokens_details": {"cached_tokens": 200}, "output_tokens": 100,
                      "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": 1100}})

    return OpenAI(api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(answer)))


@pytest.fixture
def one_task(monkeypatch):
    monkeypatch.setattr(live_shop, "TASKS", {"refund": live_shop.TASKS["refund"]})
    monkeypatch.setattr(live_shop, "ThreadPoolExecutor", lambda n: __import__("concurrent.futures").futures.ThreadPoolExecutor(1))


def test_collect_and_report(one_task, tmp_path, capsys):
    requests = []
    live_shop.collect(client(SCRIPTS, requests), 3, 1.0, tmp_path / "runs.jsonl")
    live_shop.report(tmp_path / "runs.jsonl")
    out = capsys.readouterr().out
    # 13 requests of 800 new and 200 cached input tokens and 100 output tokens
    assert "3 runs, 0.0020 USD" in out
    assert "| refund | 0 | 3 | 0 | 1 | 2 | 0 | 0 |" in out
    assert "(must be 0): 0" in out and "2 had a different state or reply, 0 did not" in out
    assert [i["type"] for i in requests[1]["input"][1:]] == ["reasoning", "function_call", "function_call"] + ["function_call_output"] * 2


def test_the_limit_stops_before_the_request(one_task, tmp_path):
    requests = []
    with pytest.raises(SystemExit, match="limit"):
        live_shop.collect(client(SCRIPTS * 9, requests), 27, 0.004, tmp_path / "runs.jsonl")
    assert 1 <= len(requests) < 27


def test_a_refused_first_request_leaves_no_file(one_task, tmp_path):
    refuse = httpx.MockTransport(lambda request: httpx.Response(429, json={"error": {"message": "no credits"}}))
    broke = OpenAI(api_key="test", max_retries=0, http_client=httpx.Client(transport=refuse))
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
