"""Read the tool calls out of an agent run."""
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any


def _plain(value: Any) -> Any:
    """Write 2.0 as 2, so that both spellings of a number are the same argument."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


@dataclass(frozen=True)
class Call:
    """One tool call. Two calls are the same when the tool and all arguments are the same."""

    name: str
    args: Mapping[str, Any] = field(compare=False, default_factory=dict)
    key: str = field(init=False, repr=False)

    def __post_init__(self):
        object.__setattr__(self, "args", _plain(self.args))
        object.__setattr__(self, "key", json.dumps(self.args, sort_keys=True, ensure_ascii=False, default=str))

    def __str__(self):
        return f"{self.name}({', '.join(f'{k}={v!r}' for k, v in self.args.items())})"


def _get(item: Any, key: str) -> Any:
    return item.get(key) if isinstance(item, Mapping) else getattr(item, key, None)


def _call(name: Any, args: Any) -> Call:
    if isinstance(args, str):
        try:
            args = json.loads(args or "{}")
        except json.JSONDecodeError:
            pass
    if not isinstance(name, str) or not isinstance(args, Mapping):
        raise ValueError(f"tool call {name!r} has arguments that are not a JSON object: {args!r}")
    return Call(name, args)


def _one(item: Any) -> Call:
    source = _get(item, "function") or item
    args = _get(source, "arguments")
    return _call(_get(source, "name"), _get(source, "args") if args is None else args)


def tool_calls(run: Iterable[Any]) -> list[Call]:
    """The tool calls of a run, in order.

    Each item is a message (OpenAI chat, Anthropic or LangChain) or an OpenAI Responses item, as
    a dict or an object, a
    `Call`, a `(name, args)` pair, or a `{"name": ..., "args": ...}` dict. Anything else raises
    an error, because a run that was silently read as empty would make a test pass.
    """
    out: list[Call] = []
    for item in run:
        if isinstance(item, Call):
            out.append(item)
        elif isinstance(item, tuple) and len(item) == 2:
            out.append(_call(*item))
        elif _get(item, "type") == "function_call":
            out.append(_one(item))
        elif _get(item, "type") in ("function_call_output", "reasoning"):
            continue
        elif isinstance(item, Mapping) and "role" not in item and "name" in item and ("args" in item or "arguments" in item):
            out.append(_one(item))
        else:
            out.extend(_message(item))
    return out


def _message(item: Any) -> list[Call]:
    has_content = "content" in item if isinstance(item, Mapping) else hasattr(item, "content")
    calls = _get(item, "tool_calls")
    if not has_content and not calls or _get(item, "function_call"):
        raise TypeError(f"cannot read tool calls from {item!r}; pass (name, args) pairs instead")
    # LangChain lists a call twice for Anthropic models: in tool_calls and as a content block.
    if calls or _get(item, "invalid_tool_calls"):
        return [_one(c) for c in [*(calls or []), *(_get(item, "invalid_tool_calls") or [])]]
    content = _get(item, "content")
    if content is None or isinstance(content, str):
        return []
    return [_call(_get(b, "name"), _get(b, "input")) for b in content if _get(b, "type") == "tool_use"]
