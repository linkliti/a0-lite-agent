from typing import Any, override

from agent import Agent
from helpers import tokens
from helpers.extension import Extension
from langchain_core.messages import HumanMessage
from langchain_core.prompts import ChatPromptTemplate

EMPTY_EXTRAS = "[EXTRAS]\n{}"


class LiteTrimEmptyExtras(Extension):
    @override
    def execute(self, data: dict[str, Any] | None = None, **kwargs: Any) -> None:
        if not self.agent:
            return
        payload = data or {}
        if payload.get("exception"):
            return
        prompt = payload.get("result")
        if not isinstance(prompt, list) or not prompt:
            return
        if _trim(prompt):
            _sync_records(self.agent, _loop_data(payload), prompt)


def _trim(prompt: list[Any]) -> bool:
    # the framework renders the block every turn; an empty one tells the model nothing
    last = prompt[-1]
    if not isinstance(last, HumanMessage) or not isinstance(last.content, str):
        return False
    if last.content == EMPTY_EXTRAS:
        prompt.pop()
        return True
    if last.content.endswith("\n" + EMPTY_EXTRAS):
        last.content = last.content[: -(len(EMPTY_EXTRAS) + 1)]
        return True
    return False


def _loop_data(payload: dict[str, Any]) -> Any:
    # an end hook gets the call in the payload: prepare_prompt passes loop data by keyword
    kwargs = payload.get("kwargs")
    if isinstance(kwargs, dict) and kwargs.get("loop_data") is not None:
        return kwargs["loop_data"]
    args = payload.get("args")
    return args[0] if isinstance(args, tuple) and args else None


def _drop_extras_usage(window: dict[str, Any], total: int) -> None:
    # the trimmed empty block was still counted as extras; the remainder bucket takes its tokens
    usage = window.get("usage")
    if not isinstance(usage, dict) or not usage.get("extras"):
        return
    usage = dict(usage)
    usage["extras"] = 0
    others = sum(value for key, value in usage.items() if key != "system_prompt")
    usage["system_prompt"] = max(total - others, 0)
    window["usage"] = usage


def _sync_records(agent: Agent, loop_data: Any, prompt: list[Any]) -> None:
    # the stored window and the prepared responses text must match the trimmed prompt
    text = ChatPromptTemplate.from_messages(prompt).format()
    total = tokens.approximate_prompt_tokens(text)
    window = agent.get_data(Agent.DATA_NAME_CTX_WINDOW)
    window = dict(window) if isinstance(window, dict) else {}
    window["text"] = text
    window["tokens"] = total
    _drop_extras_usage(window, total)
    agent.set_data(Agent.DATA_NAME_CTX_WINDOW, window)
    params = getattr(loop_data, "params_temporary", None)
    prepared = params.get("responses_history") if isinstance(params, dict) else None
    if isinstance(prepared, dict) and "text" in prepared:
        prepared["text"] = text
