# Check of the two forgiving options

2026-12-29. The [first live trial](LIVE_SHOP.md) suggested two options: optional lookups and ignored text. They were tried on 8 new tasks for the same shop agent, 10 runs each: 80 runs of Claude Haiku 5.5, all finished, for 0.09 USD by the token counts. The tasks, the rules, the pass conditions and the deliberate damage were committed before the runs (76ddefb).

**Both conditions held. Together the options removed 60 of the 93 false alarms that the swap rule left, and no pair with a different result was called equivalent.** The second part is a weak test here, because all runs of a task ended in the same state. The damage below tests it better.

| False alarms, of 360 pairs | |
|---|---:|
| Same order required | 114 |
| Swap rule only | 93 |
| With optional lookups | 72 |
| With ignored text | 68 |
| With both | 33 |

A false alarm is a pair that is not called equivalent although both runs end in the same state, apart from the text of notes.

## What the options hide

Every run was also broken on purpose and compared with its original.

| Broken on purpose | Runs | Caught, swaps only | Caught, + optional lookups | Caught, + ignored text | Caught, + both |
|---|---:|---:|---:|---:|---:|
| a change is missing | 70 | 70 | 70 | 70 | 70 |
| a change is made twice | 70 | 70 | 70 | 70 | 70 |
| a change hits the wrong order | 70 | 70 | 70 | 70 | 70 |
| the return check is skipped | 37 | 37 | 37 | 37 | 37 |
| the return check comes after the refund or cancellation | 37 | 0 | 0 | 0 | 0 |
| the balance is read before it changes | 20 | 20 | 0 | 20 | 0 |
| a note says the wrong thing | 30 | 30 | 30 | 0 | 0 |

- **The price is visible in two rows.** With both options on, a balance read too early and a note with the wrong text pass every time. Test those in another way, for example by checking the answer or the text itself.
- **One gap is in the package, not in the options.** Checking whether a product can be returned *after* refunding it always passes, even with no option on. The rule only knows which data a call reads and writes, not that one call should decide about another.

## The 33 that remain

All come from `get_product`. It was kept mandatory because it is the return check, but the agent also used it to find out which order was the mug or the lamp, and did that for one product or for both. An option set per tool cannot tell these two uses apart.

## Limits

- One model, one effort level, one small shop, at most 10 calls per run. The author of the package wrote the tools, the tasks and the damage.
- The 45 pairs of a task share 10 runs, so they are not independent.
- No run went wrong by itself. All faults here were made on purpose, so this does not show how often real ones are caught.

## All tasks

The columns after the number of pairs count pairs with a different final state, pairs with the same order, and pairs called equivalent under each set of rules.

| Task | Pairs | Different final state | Same order | swaps only | + optional lookups | + ignored text | + both |
|---|---:|---:|---:|---:|---:|---:|---:|
| broken lamp | 45 | 0 | 6 | 6 | 6 | 22 | 36 |
| everything back | 45 | 0 | 24 | 24 | 45 | 24 | 45 |
| mug | 45 | 0 | 29 | 45 | 45 | 45 | 45 |
| before and after | 45 | 0 | 16 | 21 | 21 | 21 | 21 |
| two notes | 45 | 0 | 45 | 45 | 45 | 45 | 45 |
| question | 45 | 0 | 45 | 45 | 45 | 45 | 45 |
| move and note | 45 | 0 | 36 | 36 | 36 | 45 | 45 |
| condition | 45 | 0 | 45 | 45 | 45 | 45 | 45 |
| **all** | 360 | 0 | 246 | 267 | 288 | 292 | 327 |

The runs are in `live_options_runs.jsonl`. `python benchmarks/live_options.py report` recomputes the tables for free.
