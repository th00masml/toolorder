import random
from collections import Counter

import pytest

from toolorder import Call, Effects, assert_equivalent, compare

RULES = {
    "get": Effects(reads="order:{id}"),
    "set": Effects(reads="order:{id}", writes="order:{id}"),
    "list": Effects(reads="order:*"),
    "note": Effects(),
}


def c(name, id=None):
    return name, {} if id is None else {"id": id}


@pytest.mark.parametrize("x, y, may_swap", [
    (c("get", 1), c("get", 1), True),
    (c("get", 1), c("set", 2), True),
    (c("get", 1), c("set", 1), False),
    (c("set", 1), c("get", 1), False),
    (c("set", 1), c("set", 2), True),
    (c("list"), c("get", 1), True),
    (c("list"), c("set", 1), False),
    (c("note"), c("set", 1), True),
    (c("note"), c("unknown"), False),
    (c("note"), c("get"), False),  # the template needs an id
    (c("note"), c("get", [1, 2]), False),  # not a single value
    (c("set", 2.0), c("get", 2), False),  # the same number, spelled differently
])
def test_which_pairs_may_swap(x, y, may_swap):
    assert compare([x, y], [y, x], RULES).equivalent is may_swap


def test_wildcards_overlap_in_both_directions():
    rules = {"a": Effects(writes="order:*"), "b": Effects(reads="order:eu:*"), "c": Effects(reads="user:*")}
    a, b, other = ("a", {}), ("b", {}), ("c", {})
    assert not compare([a, b], [b, a], rules)
    assert not compare([b, a], [a, b], rules)
    assert compare([a, other], [other, a], rules)


def test_write_only_tools_may_not_swap():
    rules = {"set": Effects(writes="mode")}
    assert not compare([("set", {"to": 1}), ("set", {"to": 2})], [("set", {"to": 2}), ("set", {"to": 1})], rules)


def test_missing_and_extra_calls():
    diff = compare([c("get", 1), c("get", 1)], [c("get", 1), c("get", 2)], RULES)
    assert (diff.missing, diff.extra, diff.reordered) == ([Call("get", {"id": 1})], [Call("get", {"id": 2})], [])
    assert not diff


def test_repeated_calls_are_matched_by_count():
    read, write = c("get", 1), c("set", 1)
    assert compare([read, write, read], [read, write, read], RULES)
    assert not compare([read, write, read], [read, read, write], RULES)


def test_report_names_the_calls_and_the_reason():
    text = str(compare([c("get", 1), c("note"), c("set", 1)], [c("set", 1), c("note"), c("get", 1)], RULES))
    assert "set(id=1)\n           ran before get(id=1)\n           both use order:1" in text
    assert "2 harmless swaps ignored" in text


def test_long_report_says_what_it_leaves_out():
    run = [("t", {"n": n}) for n in range(6)]
    assert "... and 5 more pairs" in str(compare(run, run[::-1], {}))


def test_rule_can_be_a_function():
    rules = RULES | {"get_many": lambda args: Effects(reads=[f"order:{i}" for i in args["ids"]])}
    many = ("get_many", {"ids": [1, 2]})
    assert not compare([many, c("set", 2)], [c("set", 2), many], rules)
    assert compare([many, c("set", 3)], [c("set", 3), many], rules)


def test_bad_rules_are_errors():
    for template in ("order:{}", "order:{id.x}", "order:{id:>3}"):
        with pytest.raises(ValueError, match="plain argument names"):
            compare([c("get", 1)], [], {"get": Effects(reads=template)})
    with pytest.raises(TypeError, match="not Effects"):
        compare([c("get", 1)], [], {"get": lambda args: ["order:1"]})


def test_assert_equivalent():
    assert_equivalent([c("get", 1), c("note")], [c("note"), c("get", 1)], RULES)
    with pytest.raises(AssertionError, match="both use order:1"):
        assert_equivalent([c("get", 1), c("set", 1)], [c("set", 1), c("get", 1)], RULES)


def test_optional_calls_do_not_count():
    rules = RULES | {"list": Effects(reads="order:*", optional=True)}
    diff = compare([c("list"), c("get", 1), c("set", 1)], [c("get", 1), c("set", 1)], rules)
    assert diff and diff.skipped == [Call("list")]
    assert "optional calls in one run only: list()" in str(diff)
    assert compare([c("list"), c("set", 1)], [c("set", 1), c("list")], rules)  # nor does their order
    assert not compare([c("list"), c("get", 1), c("set", 1)], [c("set", 1), c("get", 1)], rules)
    assert not compare([c("get", 1)], [c("list")], rules)


def test_only_tools_that_write_nothing_can_be_optional():
    with pytest.raises(ValueError, match="cannot be optional"):
        Effects(writes="x", optional=True)


@pytest.mark.parametrize("as_function", [False, True])
def test_ignored_arguments_do_not_count(as_function):
    effects = Effects(writes="order:1", ignore="text")
    rules = {"note": (lambda args: effects) if as_function else effects, "get": Effects(reads="order:1")}

    def note(text, id=1):
        return "note", {"id": id, "text": text}

    assert compare([note("a")], [note("b")], rules)
    assert compare([note("a")], [("note", {"id": 1})], rules)
    assert not compare([note("a")], [note("a", id=2)], rules)
    assert not compare([note("a")], [note("a"), note("b")], rules)
    assert not compare([note("a"), ("get", {})], [("get", {}), note("b")], rules)


def test_an_ignored_argument_cannot_name_a_resource():
    rules = {"note": Effects(writes="{text}", ignore="text"), "get": Effects(reads="b")}
    diff = compare([("note", {"text": "a"}), ("get", {})], [("get", {}), ("note", {"text": "a"})], rules)
    assert "no single value for 'text'" in diff.reordered[0][2]


def execute(run):
    """Run the toy tools for real; `set` depends on the old value, so its order shows."""
    store, replies = {1: 1, 2: 1}, Counter()
    for name, args in run:
        i = args.get("id")
        if name == "set":
            store[i] = store[i] * 3 + args["add"]
        reply = tuple(store.items()) if name == "list" else store.get(i)
        replies[name, i, args.get("add"), reply] += 1
    return store, replies


def reachable(run, may_swap):
    """Every order reachable by swapping neighbours that may swap: the definition of equivalence."""
    seen, todo = {tuple(run)}, [tuple(run)]
    while todo:
        now = todo.pop()
        for i in range(len(now) - 1):
            if may_swap(now[i], now[i + 1]):
                new = (*now[:i], now[i + 1], now[i], *now[i + 2:])
                if new not in seen:
                    seen.add(new)
                    todo.append(new)
    return seen


def test_agrees_with_the_definition_and_with_execution():
    pool = [("get", 1), ("get", 2), ("set", 1, 0), ("set", 1, 1), ("set", 2, 0), ("list",), ("note",)]

    def call(t):
        return t[0], dict(zip(("id", "add"), t[1:]))

    def may_swap(x, y):
        writes = {t[1] for t in (x, y) if t[0] == "set"}
        touched = [{1, 2} if t[0] == "list" else set(t[1:2]) for t in (x, y)]
        return x == y or not writes & touched[0] & touched[1]

    rng, results = random.Random(0), Counter()
    for _ in range(3000):
        a = [rng.choice(pool) for _ in range(rng.randint(2, 6))]
        b = rng.sample(a, len(a))
        got = compare(map(call, a), map(call, b), RULES).equivalent
        assert got == (tuple(b) in reachable(a, may_swap)), (a, b)
        if got:
            assert execute(map(call, a)) == execute(map(call, b)), (a, b)
        results[got, a == b] += 1
    assert results[True, False] > 300 and results[False, False] > 300
