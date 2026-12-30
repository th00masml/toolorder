# toolorder

[![tests](https://github.com/th00masml/toolorder/actions/workflows/tests.yml/badge.svg)](https://github.com/th00masml/toolorder/actions/workflows/tests.yml)

Compare two AI agent runs and ignore only the tool-call reorderings that cannot matter.

An agent rarely repeats itself exactly. It may check the weather and then the calendar, or the other way round. That is noise. If it refunds an order *before* checking it, that is a bug. A strict comparison fails on both, and an unordered one passes both. `toolorder` tells them apart from a short description of what each tool reads and writes.

```python
from toolorder import Effects, compare

rules = {
    "get_order": Effects(reads="order:{order_id}"),
    "refund": Effects(reads="order:{order_id}", writes=["order:{order_id}", "balance"]),
    "get_weather": Effects(),
}

expected = [("get_order", {"order_id": 7}), ("get_weather", {"city": "Oslo"}), ("refund", {"order_id": 7})]
harmless = [("get_weather", {"city": "Oslo"}), ("get_order", {"order_id": 7}), ("refund", {"order_id": 7})]
harmful = [("get_weather", {"city": "Oslo"}), ("refund", {"order_id": 7}), ("get_order", {"order_id": 7})]

assert compare(expected, harmless, rules)
print(compare(expected, harmful, rules))
```

```
runs are not equivalent
  order:   refund(order_id=7)
           ran before get_order(order_id=7)
           both use order:7
  (1 harmless swap ignored)
```

## Install

```
pip install git+https://github.com/th00masml/toolorder
```

Python 3.10 or newer. The only dependency is pytest. Tested on Linux, macOS and Windows with Python 3.10 to 3.14.

## In pytest

The `check_run` fixture compares a run with one saved next to the test.

```python
def test_refund(check_run):
    check_run(my_agent("Refund order 7"), rules)
```

Save the first run with `pytest --toolorder-update`, read the file it writes under `toolorder_baselines/`, and commit it. Without a saved run the test fails, so a missing file cannot pass unnoticed. To check several runs in one test, give each a `name=`. Saved runs contain the full tool arguments, so keep personal data and secrets out of them.

To compare two runs directly, use `assert_equivalent(expected, actual, rules)`.

[`examples/test_shop.py`](https://github.com/th00masml/toolorder/blob/main/examples/test_shop.py) is a complete example that runs without a model or an API key.

## The rule

Two calls may swap when neither writes anything that the other reads or writes. Two runs are equivalent when they contain the same calls, with the same arguments, and every pair that may not swap is in the same order.

- `"order:{order_id}"` is filled in from the call's arguments.
- A name ending in `*` covers everything that starts that way: `Effects(reads="order:*")` for a tool that lists all orders.
- When a template is not enough, use a function: `lambda args: Effects(reads=[f"order:{i}" for i in args["ids"]])`.
- **Doubt counts as a dependency.** A tool missing from the rules, or a call without the argument a template needs, may not swap with anything.
- An order that your policy requires is also an effect. If identity must be checked before a refund, let `verify_identity` write `"identity"` and `refund` read it.

Two options forgive differences other than order. Both are off by default, because each can hide a real problem:

- `Effects(reads="order:*", optional=True)` leaves a lookup out of the comparison, so runs may make it or not, at any point. Do not use it for a check that must happen, such as whether a product can be returned. It is refused for tools that write something.
- `Effects(writes="order:{order_id}", ignore="text")` leaves out an argument whose wording varies, such as the text of a note. Wrong text then passes too.

Runs can be lists of OpenAI (Chat Completions or Responses), Anthropic or LangChain messages, or plain `(name, args)` pairs. A format it does not recognise raises an error instead of being read as an empty run.

## Does this happen in practice?

Yes, but how much depends on the environment. In repeated runs from [τ²-bench](https://github.com/sierra-research/tau2-bench), order alone made up between 4% and 39% of the edit distance between two runs of the same task. A read/write rule like this one removed 91–98% of that part in the retail, airline and banking environments, but only 58–66% in telecom. Those figures come from an earlier study with its own code, not from this package.

[`benchmarks/tau2_retail.py`](https://github.com/th00masml/toolorder/blob/main/benchmarks/tau2_retail.py) applies this package to the public retail runs:

| Model | Pairs of runs | Identical | Equal after ignoring harmless swaps | Swapped call pairs | Of these harmless |
|---|---|---|---|---|---|
| gpt-4.1-2025-04-14 | 684 | 248 | 278 | 334 | 329 |
| o4-mini-2025-04-16 | 684 | 180 | 233 | 510 | 493 |

The number of swapped pairs and of harmless ones matches the earlier study exactly.

A [live trial](https://github.com/th00masml/toolorder/blob/main/benchmarks/LIVE_SHOP.md) with a small shop agent was less favourable. The rule made no mistake, but it removed only 16 of the 101 false alarms of a strict comparison. Most runs differed in which lookups they made or in the wording of a note. The two options above came from that. On [new tasks](https://github.com/th00masml/toolorder/blob/main/benchmarks/LIVE_OPTIONS.md) they cut the remaining false alarms from 93 to 33, but they also hid a balance read too early and a note with the wrong text.

## Limits

- **It trusts your rules.** If a tool writes something you did not declare, a harmful swap can pass.
- **Resource names are compared as text.** If your tools accept both `W7` and `#w7` for one order, normalise them in a function.
- **It is cautious.** In telecom many settings affect one reading, so the rule keeps orders apart that made no difference when executed.
- **It does not know that a check must come first.** A return check made after the refund counts as a harmless swap, unless your rules make the two calls share something.
- **It compares calls only,** not the tools' replies or the final answer.
- **Parallel calls count in the order they are listed.** It does not warn when calls in one parallel batch conflict.

The idea is not new: this is trace equivalence from concurrency theory. That order-sensitive measures punish valid reorderings of agent runs is also [published](https://arxiv.org/abs/2607.17082).

## Development

```
uv sync
uv run pytest
```

## Licence

[MIT](https://github.com/th00masml/toolorder/blob/main/LICENSE)
