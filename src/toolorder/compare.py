"""Decide whether two runs differ only by reorderings that cannot matter.

Two calls may swap when neither writes anything the other reads or writes. Two runs are
equivalent when they contain the same calls and every pair that may not swap is in the same order.
(In concurrency theory this is Mazurkiewicz trace equivalence.)
"""
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from itertools import combinations
from string import Formatter
from typing import Any, Union

from .runs import Call, tool_calls


@dataclass(frozen=True)
class Effects:
    """What a tool reads and writes, as resource names.

    `"order:{order_id}"` is filled in from the call's arguments. A name ending in `*` stands for
    every resource that starts that way: `"order:*"` is all orders.

    Two options forgive more, and can hide a real problem:
    `optional=True` leaves the tool's calls out of the comparison. Only for tools that write nothing.
    `ignore="text"` leaves out that argument (or several), so calls that differ only there are the same.
    """

    reads: Iterable[str] = ()
    writes: Iterable[str] = ()
    optional: bool = False
    ignore: Iterable[str] = ()

    def __post_init__(self):
        for side in ("reads", "writes", "ignore"):
            value = getattr(self, side)
            object.__setattr__(self, side, (value,) if isinstance(value, str) else tuple(value))
        if self.optional and self.writes:
            raise ValueError("a tool that writes something cannot be optional")


Rules = Mapping[str, Union[Effects, Callable[[Mapping[str, Any]], Effects]]]


def _fill(template: str, call: Call) -> str:
    out = []
    for text, name, spec, conversion in Formatter().parse(template):
        out.append(text)
        if name is None:
            continue
        if not name.isidentifier() or spec or conversion:
            raise ValueError(f"{template!r}: only plain argument names such as {{order_id}} are supported")
        value = call.args.get(name)
        if value is None or isinstance(value, (list, dict)):
            raise LookupError(f"{call} has no single value for {name!r}")
        out.append(str(value))
    return "".join(out)


def _rule(call: Call, rules: Rules) -> Union[Effects, None]:
    rule = rules.get(call.name)
    if rule is None or isinstance(rule, Effects):
        return rule
    found = rule(call.args)
    if not isinstance(found, Effects):
        raise TypeError(f"the rule for {call.name} returned {found!r}, not Effects")
    return found


def _split(calls: list[Call], rules: Rules) -> tuple[list[Call], list[Call]]:
    """The calls to compare, without their ignored arguments, and the optional calls."""
    compared, optional = [], []
    for call in calls:
        rule = _rule(call, rules)
        if rule and rule.ignore:
            call = Call(call.name, {k: v for k, v in call.args.items() if k not in rule.ignore})
        (optional if rule and rule.optional else compared).append(call)
    return compared, optional


def _effects(call: Call, rules: Rules) -> Union[Effects, str]:
    """The call's effects, or the reason why they are unknown."""
    rule = _rule(call, rules)
    if rule is None:
        return f"{call.name} is not in the rules"
    if rules[call.name] is not rule:  # made by a function, so already filled in
        return rule
    try:
        return Effects(*([_fill(t, call) for t in side] for side in (rule.reads, rule.writes)))
    except LookupError as error:
        return str(error)


def _overlap(a: str, b: str) -> bool:
    if a.endswith("*") and b.endswith("*"):
        return a[:-1].startswith(b[:-1]) or b[:-1].startswith(a[:-1])
    if a.endswith("*"):
        return b.startswith(a[:-1])
    if b.endswith("*"):
        return a.startswith(b[:-1])
    return a == b


def _why_not(a: Union[Effects, str], b: Union[Effects, str]) -> str:
    """Why two calls may not swap; empty when they may. Unknown effects never may."""
    for side in (a, b):
        if isinstance(side, str):
            return side
    for x, y in ((a, b), (b, a)):
        for written in x.writes:
            for used in (*y.reads, *y.writes):
                if _overlap(written, used):
                    return f"both use {used if written.endswith('*') else written}"
    return ""


@dataclass(frozen=True)
class Diff:
    """The result of `compare`. It is true when the runs are equivalent."""

    missing: list[Call]
    """Calls of the expected run that the actual run lacks."""
    extra: list[Call]
    """Calls that only the actual run has."""
    reordered: list[tuple[Call, Call, str]]
    """Pairs in the expected order that the actual run reversed although they may not swap, with the reason."""
    harmless: int
    """How many reversed pairs may swap."""
    skipped: list[Call]
    """Calls of optional tools that only one of the runs has."""

    @property
    def equivalent(self) -> bool:
        return not (self.missing or self.extra or self.reordered)

    def __bool__(self):
        return self.equivalent

    def __str__(self):
        ignored = f"{self.harmless} harmless swap{'' if self.harmless == 1 else 's'} ignored"
        if self.skipped:
            ignored += f"; optional calls in one run only: {', '.join(map(str, self.skipped))}"
        if self.equivalent:
            return f"runs are equivalent ({ignored})"
        lines = ["runs are not equivalent"]
        lines += [f"  missing: {c}" for c in self.missing]
        lines += [f"  extra:   {c}" for c in self.extra]
        for first, second, why in self.reordered[:10]:
            lines += [f"  order:   {second}", f"           ran before {first}", f"           {why}"]
        if len(self.reordered) > 10:
            lines.append(f"  ... and {len(self.reordered) - 10} more pairs in the wrong order")
        return "\n".join([*lines, f"  ({ignored})"])


def _positions(calls: list[Call]) -> dict[tuple[Call, int], int]:
    seen: dict[Call, int] = defaultdict(int)
    out = {}
    for position, call in enumerate(calls):
        out[call, seen[call]] = position
        seen[call] += 1
    return out


def compare(expected: Iterable[Any], actual: Iterable[Any], rules: Rules) -> Diff:
    """Compare two runs. See `tool_calls` for the accepted formats.

    A tool that is not in `rules` may not swap with anything. A repeated call is matched by
    count: the first with the first, the second with the second.
    """
    (a, a_optional), (b, b_optional) = (_split(tool_calls(run), rules) for run in (expected, actual))
    x, y = Counter(a_optional), Counter(b_optional)
    skipped = list(((x - y) + (y - x)).elements())
    effects = {call: _effects(call, rules) for call in {*a, *b}}
    where = _positions(b)
    shared = [(call, where[call, n]) for (call, n) in _positions(a) if (call, n) in where]
    reordered, harmless = [], 0
    for (x, i), (y, j) in combinations(shared, 2):
        if i > j:
            why = _why_not(effects[x], effects[y])
            if why:
                reordered.append((x, y, why))
            else:
                harmless += 1
    return Diff(list((Counter(a) - Counter(b)).elements()), list((Counter(b) - Counter(a)).elements()),
                reordered, harmless, skipped)


def assert_equivalent(expected: Iterable[Any], actual: Iterable[Any], rules: Rules) -> None:
    """Fail with a readable report unless the two runs are equivalent."""
    __tracebackhide__ = True
    diff = compare(expected, actual, rules)
    if not diff:
        raise AssertionError(str(diff))
