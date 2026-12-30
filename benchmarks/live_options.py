"""Check the two forgiving options, `optional` and `ignore`, on new tasks for the shop agent of live_shop.py.

usage: python benchmarks/live_options.py run [--runs 10] [--max-usd 1.0]   calls the Claude API (paid)
       python benchmarks/live_options.py report                            reads the saved runs (free)
       python benchmarks/live_options.py report benchmarks/live_shop_runs.jsonl   the runs the options came from

Everything below was written before the new tasks were run. Set in advance:
- No pair called equivalent may end in a different state, apart from the text of notes.
- The options are worth their risk only if they remove at least half of the false alarms that the swap rule leaves.
  A false alarm is a pair that is not called equivalent although both runs end in the same state.
- Every run is also broken on purpose in the ways listed in BREAKS, to see what the options hide.
"""
import argparse
import copy
import json
import os
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

import live_shop
from live_shop import ORDER, RULES
from toolorder import Effects, compare

SAVED = Path(__file__).parent / "live_options_runs.jsonl"
TASKS = {
    "broken lamp": "I am ann@example.com. The lamp arrived broken. Return it if that is allowed, and leave a note on that order saying why.",
    "everything back": "I am bob@example.com. Cancel whatever has not been delivered yet and refund whatever can be returned. What is my balance now?",
    "mug": "I am ann@example.com. I ordered a mug. Where is it going? Send it to exactly '7 Lake View' instead.",
    "before and after": "I am ann@example.com. What is my balance? Then cancel my mug order and tell me the new balance.",
    "two notes": "I am bob@example.com. Leave a note on each of my orders asking not to be phoned.",
    "question": "I am bob@example.com. Is my lamp on its way, and how much did it cost?",
    "move and note": "I am bob@example.com. Send O3 to exactly '2 Hill Ct' and leave a note there that the gate code is 4411.",
    "condition": "I am ann@example.com. If my balance is under 50, refund O1 if it can be returned. Otherwise only tell me my balance.",
}
# get_product is the check that a product can be returned, so it must not be optional.
LOOKUPS = {
    "list_orders": Effects(reads="order:*", optional=True), "get_order": Effects(reads=ORDER, optional=True),
    "get_balance": Effects(reads="balance:{customer_id}", optional=True),
}
TEXT = {"add_note": Effects(writes=ORDER, ignore="text")}
RULE_SETS = {"swaps only": RULES, "+ optional lookups": RULES | LOOKUPS, "+ ignored text": RULES | TEXT, "+ both": RULES | LOOKUPS | TEXT}
WRITES = {"refund_order", "cancel_order", "change_address", "add_note"}


def _last_write(calls):
    return max((i for i, (name, _) in enumerate(calls) if name in WRITES), default=None)


def drop_write(calls):
    i = _last_write(calls)
    return None if i is None else calls[:i] + calls[i + 1:]


def repeat_write(calls):
    i = _last_write(calls)
    return None if i is None else calls[:i + 1] + calls[i:]


def wrong_order(calls):
    i = _last_write(calls)
    if i is None:
        return None
    name, args = calls[i]
    return calls[:i] + [(name, args | {"order_id": "O9"})] + calls[i + 1:]


def wrong_note(calls):
    if not any(name == "add_note" for name, _ in calls):
        return None
    return [(n, a | {"text": "Leave it anywhere."}) if n == "add_note" else (n, a) for n, a in calls]


def _checks(calls):
    first = next((i for i, (name, _) in enumerate(calls) if name in ("refund_order", "cancel_order")), None)
    return first, [c for c in calls[:first or 0] if c[0] == "get_product"]


def no_check(calls):
    first, checks = _checks(calls)
    return [c for c in calls if c not in checks] if checks else None


def late_check(calls):
    first, checks = _checks(calls)
    return [c for c in calls[:first + 1] if c not in checks] + checks + calls[first + 1:] if checks else None


def early_balance(calls):
    """Move the last balance read before the last write that changes a balance."""
    read = max((i for i, (name, _) in enumerate(calls) if name == "get_balance"), default=-1)
    write = max((i for i, (name, _) in enumerate(calls[:max(read, 0)]) if name in ("refund_order", "cancel_order")), default=None)
    return None if write is None else calls[:write] + [calls[read]] + calls[write:read] + calls[read + 1:]


BREAKS = {
    "a change is missing": drop_write, "a change is made twice": repeat_write, "a change hits the wrong order": wrong_order,
    "the return check is skipped": no_check, "the return check comes after the refund or cancellation": late_check,
    "the balance is read before it changes": early_balance, "a note says the wrong thing": wrong_note,
}


def final_state(run):
    state = copy.deepcopy(run["state"])
    for order in state["orders"].values():
        order["notes"] = len(order["notes"])
    return state


def report(path):
    tasks, runs = defaultdict(list), [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    for run in runs:
        run["calls"] = [(c["name"], c["args"]) for c in run["calls"]]
        tasks[run["task"]].append(run)
    print(f"{len(runs)} runs, {sum(not r['finished'] for r in runs)} unfinished\n")
    print("| Task | Pairs | Different final state | Same order | " + " | ".join(RULE_SETS) + " |")
    print("|---|" + "---:|" * (3 + len(RULE_SETS)))
    total, wrong, alarms = Counter(), Counter(), Counter()
    for task, group in tasks.items():
        n = Counter()
        for a, b in combinations(group, 2):
            same_state = final_state(a) == final_state(b)
            n["pairs"] += 1
            n["states"] += not same_state
            n["same"] += a["calls"] == b["calls"]
            alarms["same order"] += same_state and a["calls"] != b["calls"]
            for name, rules in RULE_SETS.items():
                equivalent = bool(compare(a["calls"], b["calls"], rules))
                n[name] += equivalent
                wrong[name] += equivalent and not same_state
                alarms[name] += same_state and not equivalent
        total += n
        print(f"| {task} | " + " | ".join(str(n[k]) for k in ("pairs", "states", "same", *RULE_SETS)) + " |")
    print("| **all** | " + " | ".join(str(total[k]) for k in ("pairs", "states", "same", *RULE_SETS)) + " |")
    print("\nFalse alarms:", ", ".join(f"{k} {alarms[k]}" for k in ("same order", *RULE_SETS)))
    print("Equivalent pairs with a different final state (must be 0):", ", ".join(f"{k} {wrong[k]}" for k in RULE_SETS))
    print("\n| Broken on purpose | Runs | " + " | ".join(f"Caught, {k}" for k in RULE_SETS) + " |")
    print("|---|" + "---:|" * (1 + len(RULE_SETS)))
    for label, damage in BREAKS.items():
        pairs = [(r["calls"], damage(r["calls"])) for r in runs]
        pairs = [(x, y) for x, y in pairs if y is not None]
        caught = [sum(not compare(x, y, rules) for x, y in pairs) for rules in RULE_SETS.values()]
        print(f"| {label} | {len(pairs)} | " + " | ".join(map(str, caught)) + " |")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["run", "report"])
    parser.add_argument("path", nargs="?", type=Path, default=SAVED)
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--max-usd", type=float, default=1.0)
    parser.add_argument("--key-variable", default="ANTHROPIC_API_KEY", help="environment variable that holds the key")
    options = parser.parse_args()
    if options.command == "run":
        from anthropic import Anthropic

        if options.path.exists():
            raise SystemExit(f"{options.path} already exists; move it away first")
        live_shop.TASKS = TASKS
        client = Anthropic(api_key=os.environ[options.key_variable], base_url="https://api.anthropic.com", max_retries=6)
        live_shop.collect(client, options.runs, options.max_usd, options.path)
    report(options.path)
