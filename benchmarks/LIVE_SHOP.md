# Live trial: a small shop agent

2026-12-29. Claude Haiku 5.5 at low effort did 8 tasks 10 times each: 80 runs, all finished, for 0.06 USD by the token counts. The tools change a real in-memory store, so the rule can be checked against what happened.

**The rule was right but helped little. It removed 16 of the 101 false alarms of a strict comparison, all in one task.** In this trial an unordered comparison would have done just as well, because no swap that matters occurred.

| Task | Pairs of runs | Same order | Equivalent | Other calls |
|---|---:|---:|---:|---:|
| refund | 45 | 45 | 45 | 0 |
| cancel | 45 | 22 | 22 | 23 |
| address | 45 | 36 | 36 | 9 |
| overview | 45 | 45 | 45 | 0 |
| two changes | 45 | 36 | 36 | 9 |
| refused | 45 | 29 | 45 | 0 |
| note | 45 | 22 | 22 | 23 |
| compare | 45 | 24 | 24 | 21 |
| **all** | 360 | 259 | 275 | 85 |

- **The rule held.** All 275 equivalent pairs had the same final state and the same tool replies.
- **Order was not the main source of difference; the choice of calls was.** The other 85 pairs did not contain the same calls. In 62 of them only lookups differed: one run listed the orders, another opened one. In 23 only the wording of a note differed.
- **None of the 101 alarms was a real problem.** Apart from the wording of the notes, every run of a task ended in the same state.

## What this means for the package

For an agent like this one, `toolorder` alone would still fail a test in 85 of 360 comparisons. Two things would matter more than the swap rule: letting chosen lookups differ, and ignoring chosen free-text arguments. Both can hide real problems, such as an agent that skips a check, so they have to be switched on per tool. They were added afterwards and [checked on new tasks](LIVE_OPTIONS.md).

## Limits

- One model, one effort level, short tasks and at most 7 calls per run. In the longer tau2-bench retail runs, swaps were more common.
- Ten runs give 45 pairs, and those pairs share runs, so they are not independent.
- The author of the rule also wrote the tools and the tasks.
- No harmful order occurred, so the trial says nothing about how often the rule catches one.

The runs are in `live_shop_runs.jsonl`. `python benchmarks/live_shop.py report` recomputes the table for free.
