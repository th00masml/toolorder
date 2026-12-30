"""Apply toolorder to the public tau2-bench retail runs: four runs of each of 114 tasks, two models.

usage: python benchmarks/tau2_retail.py        downloads about 47 MB to benchmarks/data once
"""
import json
from collections import defaultdict
from itertools import combinations
from pathlib import Path
from urllib.request import urlretrieve

from toolorder import Effects, compare

SOURCE = "https://raw.githubusercontent.com/sierra-research/tau2-bench/9daa383b5fe51615248e320759c86a9e100ba5fa/data/tau2/"
DATA = Path(__file__).parent / "data"
RUNS = "results/final/{}_retail_default_gpt-4.1-2025-04-14_4trials.json"


def load(name):
    path = DATA / Path(name).name
    if not path.exists():
        DATA.mkdir(exist_ok=True)
        part = path.with_suffix(".part")
        urlretrieve(SOURCE + name, part)
        part.replace(path)
    return json.loads(path.read_text(encoding="utf-8"))


ORDERS = load("domains/retail/db.json")["orders"]
ORDER, USER = "order:{order_id}", ["address:{user_id}", "gift:{user_id}"]


def order_write(writes_gift_card):
    """Changing an order also uses its owner's gift card balance when it is paid or refunded with one."""
    def rule(args):
        order = f"order:{args.get('order_id')}"
        owner = ORDERS.get(args.get("order_id"), {}).get("user_id")
        always = writes_gift_card == "always"
        gift = [f"gift:{owner}"] if owner and (always or str(args.get("payment_method_id")).startswith("gift_card")) else []
        return Effects([order, *gift], [order, *gift] if writes_gift_card else [order])
    return rule


# Read from the source code of the tools. Products and lookups never change.
RULES = {
    **dict.fromkeys(["calculate", "find_user_id_by_email", "find_user_id_by_name_zip", "get_product_details",
                     "get_item_details", "list_all_product_types", "transfer_to_human_agents"], Effects()),
    "get_order_details": Effects(reads=ORDER),
    "get_user_details": Effects(reads=USER),
    "modify_user_address": Effects(reads=USER, writes=USER[0]),
    "cancel_pending_order": order_write("always"),
    "modify_pending_order_payment": order_write("always"),
    "modify_pending_order_items": order_write("if paid with it"),
    "modify_pending_order_address": order_write(None),
    "exchange_delivered_order_items": order_write(None),
    "return_delivered_order_items": order_write(None),
}


def main():
    print("| Model | Pairs of runs | Identical | Equal after ignoring harmless swaps | Swapped call pairs | Of these harmless |")
    print("|---|---|---|---|---|---|")
    for model in ("gpt-4.1-2025-04-14", "o4-mini-2025-04-16"):
        tasks = defaultdict(list)
        for run in load(RUNS.format(model))["simulations"]:
            calls = [(c["name"], c["arguments"]) for m in run["messages"] for c in m.get("tool_calls") or []]
            assert all(name in RULES for name, _ in calls)
            tasks[run["task_id"]].append(calls)
        pairs = [pair for runs in tasks.values() for pair in combinations(runs, 2)]
        diffs = [compare(a, b, RULES) for a, b in pairs]
        same = sum(d.equivalent and not d.harmless for d in diffs)
        harmless, swapped = sum(d.harmless for d in diffs), sum(d.harmless + len(d.reordered) for d in diffs)
        print(f"| {model} | {len(pairs)} | {same} | {sum(d.equivalent for d in diffs)} | {swapped} | {harmless} |")


if __name__ == "__main__":
    main()
