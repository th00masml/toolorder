from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from toolorder import Call, tool_calls

WANT = [Call("get", {"id": 1}), Call("note", {})]


def test_plain_calls():
    assert tool_calls([("get", {"id": 1}), Call("note", {})]) == WANT
    assert tool_calls([{"name": "get", "args": {"id": 1}}, {"name": "note", "arguments": "{}"}]) == WANT


def test_openai_messages():
    def fn(name, arguments):
        return {"id": "x", "type": "function", "function": {"name": name, "arguments": arguments}}

    run = [{"role": "user", "content": "hi"},
           {"role": "assistant", "content": None, "tool_calls": [fn("get", '{"id": 1}'), fn("note", "")]},
           {"role": "tool", "tool_call_id": "x", "name": "get", "content": "ok"}]
    assert tool_calls(run) == WANT
    as_object = SimpleNamespace(content=None, function_call=None, tool_calls=[
        SimpleNamespace(function=SimpleNamespace(name="get", arguments='{"id": 1}'))])
    assert tool_calls([as_object]) == WANT[:1]


def test_openai_responses_items():
    run = [{"role": "user", "content": "hi"},
           SimpleNamespace(type="reasoning", content=None),
           SimpleNamespace(type="function_call", call_id="x", name="get", arguments='{"id": 1}'),
           {"type": "function_call_output", "call_id": "x", "output": "ok"},
           {"type": "function_call", "call_id": "y", "name": "note", "arguments": "{}"},
           SimpleNamespace(type="message", role="assistant", content=[SimpleNamespace(type="output_text", text="ok")])]
    assert tool_calls(run) == WANT


def test_anthropic_messages():
    run = [{"role": "user", "content": "hi"},
           {"role": "assistant", "content": [{"type": "text", "text": "ok"},
                                             {"type": "tool_use", "id": "x", "name": "get", "input": {"id": 1}},
                                             {"type": "tool_use", "id": "y", "name": "note", "input": {}}]},
           {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "x", "content": "ok"}]}]
    assert tool_calls(run) == WANT


def test_langchain_messages_count_each_call_once():
    call = {"name": "get", "args": {"id": 1}, "id": "x"}
    block = {"type": "tool_use", "id": "x", "name": "get", "input": {"id": 1}}
    run = [HumanMessage("hi"), AIMessage([block], tool_calls=[call]), ToolMessage("ok", tool_call_id="x"),
           AIMessage("", tool_calls=[{"name": "note", "args": {}, "id": "y"}]), AIMessage("done")]
    assert tool_calls(run) == WANT


def test_langchain_invalid_calls_are_not_dropped():
    bad = AIMessage("", invalid_tool_calls=[{"name": "get", "args": "{oops", "id": "x", "error": None}])
    with pytest.raises(ValueError, match="not a JSON object"):
        tool_calls([bad])


@pytest.mark.parametrize("item", [
    "get",
    {"messages": []},
    {"role": "model", "parts": []},
    {"role": "assistant", "content": None, "function_call": {"name": "get", "arguments": "{}"}},
    {"type": "web_search_call", "id": "x"},
])
def test_unknown_formats_are_errors(item):
    with pytest.raises(TypeError, match="cannot read tool calls"):
        tool_calls([item])


@pytest.mark.parametrize("args", ["{oops", "[1]", None, 3])
def test_bad_arguments_are_errors(args):
    with pytest.raises(ValueError, match="not a JSON object"):
        tool_calls([("get", args)])


def test_calls_are_equal_when_their_arguments_are():
    assert Call("t", {"a": 1, "b": [2.0]}) == Call("t", {"b": [2], "a": 1.0})
    assert Call("t", {"a": 1}) != Call("t", {"a": "1"})
    assert Call("t", {"a": 1}) != Call("t", {"a": True})
