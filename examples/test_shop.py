"""A shop agent whose runs vary. `agent` stands in for a real one: it replays scripted runs.

Run with: pytest examples
"""
import json

import pytest

from toolorder import Effects, assert_equivalent

RULES = {
    "verify_identity": Effects(writes="identity"),
    "get_order": Effects(reads="order:{order_id}"),
    "get_shipping": Effects(reads="shipping:{order_id}"),
    "refund": Effects(reads=["identity", "order:{order_id}"], writes=["order:{order_id}", "balance"]),
    "get_balance": Effects(reads="balance"),
}

IDENTITY = ("verify_identity", {"email": "ann@example.com"})
ORDER = ("get_order", {"order_id": 7})
SHIPPING = ("get_shipping", {"order_id": 7})
REFUND = ("refund", {"order_id": 7})
BALANCE = ("get_balance", {})

RUNS = {
    "usual": [IDENTITY, ORDER, SHIPPING, REFUND, BALANCE],
    "looks up shipping first": [SHIPPING, IDENTITY, ORDER, REFUND, BALANCE],
    "refunds before checking the order": [IDENTITY, SHIPPING, REFUND, ORDER, BALANCE],
    "refunds before checking identity": [ORDER, SHIPPING, REFUND, IDENTITY, BALANCE],
}


def agent(style):
    """OpenAI-style messages, one tool call each."""
    return [{"role": "assistant", "content": None,
             "tool_calls": [{"type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}
            for name, args in RUNS[style]]


def test_agent_still_works_as_saved(check_run):
    check_run(agent("looks up shipping first"), RULES)  # the saved run is the usual one


@pytest.mark.parametrize("style, reason", [
    ("refunds before checking the order", "both use order:7"),
    ("refunds before checking identity", "both use identity"),
])
def test_harmful_orders_are_caught(style, reason):
    with pytest.raises(AssertionError, match=reason):
        assert_equivalent(agent("usual"), agent(style), RULES)
