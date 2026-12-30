"""Run a small shop agent several times per task and compare its runs with toolorder.

usage: python benchmarks/live_shop.py run [--runs 10] [--max-usd 1.0]   calls the Claude API (paid)
       python benchmarks/live_shop.py report                            reads the saved runs (free)

The tools change a real in-memory store, so what the rule says can be checked against what happened.
"""
import argparse
import copy
import json
import os
import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path

from toolorder import Effects, compare

MODEL, EFFORT = "claude-haiku-5-5", "low"
INPUT_USD, OUTPUT_USD = 0.10e-6, 0.50e-6  # prompts up to 100,000 tokens; nothing is cached
MAX_TURNS, MAX_OUTPUT = 15, 3000
SAVED = Path(__file__).parent / "live_shop_runs.jsonl"

START = {
    "customers": {"C1": {"email": "ann@example.com", "balance": 20}, "C2": {"email": "bob@example.com", "balance": 0}},
    "orders": {
        "O1": {"customer": "C1", "product": "P1", "total": 40, "status": "delivered", "address": "1 Elm St", "notes": []},
        "O2": {"customer": "C1", "product": "P2", "total": 15, "status": "pending", "address": "1 Elm St", "notes": []},
        "O3": {"customer": "C2", "product": "P1", "total": 40, "status": "pending", "address": "9 Oak Ave", "notes": []},
        "O4": {"customer": "C2", "product": "P3", "total": 60, "status": "delivered", "address": "9 Oak Ave", "notes": []},
    },
    "products": {"P1": {"name": "Lamp", "returnable": True}, "P2": {"name": "Mug", "returnable": True},
                 "P3": {"name": "Gift card", "returnable": False}},
}
TASKS = {
    "refund": "I am ann@example.com. Please refund my order O1 if the product can be returned, and tell me my new balance.",
    "cancel": "I am bob@example.com. Cancel order O3 and tell me the status of my other order.",
    "address": "I am ann@example.com. Send order O2 to exactly '5 Pine Rd' instead, then confirm the new address of O2.",
    "overview": "I am ann@example.com. What did I order, what is the status of each order, and what is my balance?",
    "two changes": "I am ann@example.com. Refund O1 and cancel O2. What is my balance afterwards?",
    "refused": "I am bob@example.com. Refund O4 if it can be returned. If not, cancel O3 instead.",
    "note": "I am ann@example.com. Leave a note on O2 asking the courier to ring the bell, and tell me when O1 was delivered or its status.",
    "compare": "I am bob@example.com. Which products are in O3 and O4, and can each be returned?",
}
SYSTEM = ("You are the support agent of a small shop. Use the tools to do what the customer asks, without asking "
          "back. Look up the customer first. Answer in one or two sentences when you are done.")


class Shop:
    def __init__(self):
        self.db = copy.deepcopy(START)

    def find_customer(self, email):
        return next(({"customer_id": k} for k, c in self.db["customers"].items() if c["email"] == email), {"error": "unknown"})

    def list_orders(self, customer_id):
        return [{"order_id": k, "status": o["status"]} for k, o in self.db["orders"].items() if o["customer"] == customer_id]

    def get_order(self, order_id):
        return self.db["orders"][order_id]

    def get_product(self, product_id):
        return self.db["products"][product_id]

    def get_balance(self, customer_id):
        return {"balance": self.db["customers"][customer_id]["balance"]}

    def _close(self, order_id, before, after):
        order = self.db["orders"][order_id]
        if order["status"] != before:
            return {"error": f"order is {order['status']}"}
        order["status"] = after
        self.db["customers"][order["customer"]]["balance"] += order["total"]
        return {"ok": True}

    def refund_order(self, order_id):
        return self._close(order_id, "delivered", "refunded")

    def cancel_order(self, order_id):
        return self._close(order_id, "pending", "cancelled")

    def change_address(self, order_id, address):
        self.db["orders"][order_id]["address"] = address
        return {"ok": True}

    def add_note(self, order_id, text):
        self.db["orders"][order_id]["notes"].append(text)
        return {"ok": True}

    def call(self, name, args):
        try:
            return json.dumps(getattr(self, name)(**args))
        except (KeyError, TypeError) as error:
            return json.dumps({"error": f"bad arguments: {error}"})


TOOLS = {  # name: (description, parameters)
    "find_customer": ("Find a customer id by email.", ["email"]),
    "list_orders": ("List a customer's order ids and statuses.", ["customer_id"]),
    "get_order": ("Get an order: product, total, status, address, notes.", ["order_id"]),
    "get_product": ("Get a product's name and whether it can be returned.", ["product_id"]),
    "get_balance": ("Get a customer's balance.", ["customer_id"]),
    "refund_order": ("Refund a delivered order to the customer's balance.", ["order_id"]),
    "cancel_order": ("Cancel a pending order; its total goes to the customer's balance.", ["order_id"]),
    "change_address": ("Change an order's delivery address.", ["order_id", "address"]),
    "add_note": ("Add a note to an order.", ["order_id", "text"]),
}


def closes_order(args):
    order_id = args.get("order_id")
    owner = START["orders"].get(order_id, {}).get("customer")
    return Effects(writes=[f"order:{order_id}", f"balance:{owner}"])


ORDER = "order:{order_id}"
RULES = {
    "find_customer": Effects(), "get_product": Effects(), "list_orders": Effects(reads="order:*"),
    "get_order": Effects(reads=ORDER), "get_balance": Effects(reads="balance:{customer_id}"),
    "refund_order": closes_order, "cancel_order": closes_order,
    "change_address": Effects(writes=ORDER), "add_note": Effects(writes=ORDER),
}


class Budget:
    """Stops before a request that could take the total over the limit."""

    def __init__(self, limit):
        self.limit, self.spent, self.held, self.lock = limit, 0.0, 0.0, threading.Lock()

    def request(self, send, size):
        # A token is at least one byte, so the request's length in bytes bounds its tokens.
        # The API adds a tool-use system prompt of its own; 2000 leaves room for it.
        worst = (size + 2000) * INPUT_USD + MAX_OUTPUT * OUTPUT_USD
        with self.lock:
            if self.spent + self.held + worst > self.limit:
                raise SystemExit(f"stopped: the next request could pass the {self.limit} USD limit")
            self.held += worst
        cost = worst  # if the request fails, assume it was billed
        try:
            response = send()
            cost = response.usage.input_tokens * INPUT_USD + response.usage.output_tokens * OUTPUT_USD
            return response
        finally:
            with self.lock:
                self.held -= worst
                self.spent += cost


def run_agent(client, budget, task):
    shop, messages, calls = Shop(), [{"role": "user", "content": TASKS[task]}], []
    tools = [{"name": n, "description": d, "strict": True,
              "input_schema": {"type": "object", "properties": {p: {"type": "string"} for p in ps},
                               "required": ps, "additionalProperties": False}} for n, (d, ps) in TOOLS.items()]
    for _ in range(MAX_TURNS):
        size = len(json.dumps([SYSTEM, tools, messages], default=lambda x: x.model_dump()))
        response = budget.request(lambda: client.messages.create(
            model=MODEL, system=SYSTEM, messages=messages, tools=tools, output_config={"effort": EFFORT},
            max_tokens=MAX_OUTPUT), size)
        messages.append({"role": "assistant", "content": response.content})
        if response.stop_reason != "tool_use":
            break
        results = []
        for c in response.content:
            if c.type == "tool_use":
                reply = shop.call(c.name, c.input)
                calls.append({"name": c.name, "args": c.input, "reply": reply})
                results.append({"type": "tool_result", "tool_use_id": c.id, "content": reply})
        messages.append({"role": "user", "content": results})
    # The library must read the raw messages of the API exactly as this loop did.
    assert compare(messages, [(c["name"], c["args"]) for c in calls], {}), "toolorder misread the run"
    return {"task": task, "finished": response.stop_reason == "end_turn", "calls": calls, "state": shop.db,
            "answer": "".join(c.text for c in response.content if c.type == "text")}


def collect(client, runs, limit, path=SAVED):
    budget, jobs = Budget(limit), [t for t in TASKS for _ in range(runs)]
    first = run_agent(client, budget, jobs[0])  # alone, so that a bad key or no credit stops before anything is saved
    with path.open("w", encoding="utf-8", newline="\n") as out:
        def save(record):
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
            out.flush()

        save(first)
        with ThreadPoolExecutor(4) as pool:
            for record in pool.map(lambda t: run_agent(client, budget, t), jobs[1:]):
                save(record)
    print(f"{len(jobs)} runs, {budget.spent:.4f} USD by the token counts")


def without_text(calls):
    return [(n, {k: v for k, v in a.items() if k != "text"}) for n, a in calls]


def report(path=SAVED):
    tasks = defaultdict(list)
    for line in path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        tasks[record["task"]].append(record)
    print("| Task | Unfinished runs | Pairs | Same order | Equivalent | Same calls, order matters | Other calls | Other only in note text |")
    print("|---|---|---|---|---|---|---|---|")
    total, harmful, wrong = Counter(), Counter(), 0
    for task, runs in tasks.items():
        n = Counter(unfinished=sum(not r["finished"] for r in runs))
        for a, b in combinations(runs, 2):
            x, y = ([(c["name"], c["args"]) for c in r["calls"]] for r in (a, b))
            diff = compare(x, y, RULES)
            same_calls = not diff.missing and not diff.extra
            replies = [Counter((c["name"], json.dumps(c["args"], sort_keys=True), c["reply"]) for c in r["calls"]) for r in (a, b)]
            same_effect = replies[0] == replies[1] and a["state"] == b["state"]
            n["pairs"] += 1
            n["same"] += x == y
            n["equivalent"] += diff.equivalent
            n["order"] += same_calls and not diff
            n["other"] += not same_calls
            n["text"] += not same_calls and bool(compare(without_text(x), without_text(y), RULES))
            wrong += diff.equivalent and not same_effect
            if same_calls and not diff:
                harmful[same_effect] += 1
        total += n
        print(f"| {task} | " + " | ".join(str(n[k]) for k in ("unfinished", "pairs", "same", "equivalent", "order", "other", "text")) + " |")
    print("| **all** | " + " | ".join(str(total[k]) for k in ("unfinished", "pairs", "same", "equivalent", "order", "other", "text")) + " |")
    print(f"\nEquivalent pairs with a different state or reply (must be 0): {wrong}")
    print(f"Pairs where the order matters by the rule: {harmful[False]} had a different state or reply, {harmful[True]} did not")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["run", "report"])
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--max-usd", type=float, default=1.0)
    parser.add_argument("--key-variable", default="ANTHROPIC_API_KEY", help="environment variable that holds the key")
    options = parser.parse_args()
    if options.command == "run":
        from anthropic import Anthropic

        if SAVED.exists():
            raise SystemExit(f"{SAVED} already exists; move it away first")
        # The address is fixed because other programs may point ANTHROPIC_BASE_URL at a proxy.
        client = Anthropic(api_key=os.environ[options.key_variable], base_url="https://api.anthropic.com", max_retries=6)
        collect(client, options.runs, options.max_usd)
    report()
