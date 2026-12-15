from typing import Any, override

from helpers import extract_tools
from helpers.extension import Extension

KEYS = (
    "thoughts",
    "headline",
    "tool_name",
    "tool_args",
)  # every reply carries all four


class LiteMissingKeys(Extension):
    @override
    def execute(self, data: dict[str, Any] | None = None, **kwargs: Any) -> None:
        # the framework's own handling stays as it is; this only names the keys the model left out
        if not self.agent or not isinstance(data, dict) or data.get("exception"):
            return
        message = _message(data)
        if not isinstance(message, str):
            return
        request = extract_tools.json_parse_dirty(message)
        if not isinstance(request, dict):
            return
        missing = [key for key in KEYS if not _present(request, key)]
        if missing:
            self.agent.hist_add_warning(_hint(missing))


def _message(data: dict[str, Any]) -> Any:
    # the call is bound: its first argument is the agent and the second the message
    kwargs = data.get("kwargs")
    if isinstance(kwargs, dict) and isinstance(kwargs.get("msg"), str):
        return kwargs["msg"]
    args = data.get("args")
    return args[1] if isinstance(args, tuple) and len(args) > 1 else None


def _present(request: dict[str, Any], key: str) -> bool:
    value = request.get(key)
    if key == "thoughts":
        return isinstance(value, list)
    if key == "tool_args":
        return isinstance(value, dict)
    return isinstance(value, str) and bool(value.strip())


def _hint(missing: list[str]) -> str:
    names = ", ".join(f"`{key}`" for key in missing)
    return (
        f"Your last message omitted {names}. Every reply must be exactly one JSON tool call "
        "with all four keys: thoughts, headline, tool_name, tool_args."
    )
