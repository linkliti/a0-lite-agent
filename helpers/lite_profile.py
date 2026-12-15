# shared pieces of the lite profile: the one-line text helper and the secret alias rule

from typing import Any

from helpers.errors import RepairableException

CONTROL = {  # control characters as text, all but tab and line break: ctrl+c as ^C
    code: f"^{chr(code ^ 64)}" if code < 128 else f"\\x{code:x}"
    for code in (*range(32), *range(127, 160))
    if code not in (9, 10)
}


def flat(text: str) -> str:
    # a text as one line: control characters as ^C, white space collapsed
    text = " ".join(text.split()).translate(CONTROL)
    return "".join(char for char in text if char.isprintable())


def replace_tool_secrets(agent: Any, tool_args: dict[str, Any] | None) -> None:
    # the framework replaces aliases in top-level strings only; the batch argument nests strings deeper
    from helpers.secrets import get_secrets_manager

    if not agent or not tool_args:
        return
    manager = get_secrets_manager(agent.context)

    def swap(value: Any) -> Any:
        if isinstance(value, str):
            try:
                return manager.replace_placeholders(value)
            except RepairableException:
                # the framework's own refusal lists the aliases, which this profile does not show the model
                raise RepairableException(
                    "secret alias not available to this profile"
                ) from None
        if isinstance(value, dict):
            return {swap(key): swap(item) for key, item in value.items()}
        if isinstance(value, list):
            return [swap(item) for item in value]
        if isinstance(value, tuple):
            return tuple(swap(item) for item in value)
        return value

    for key, value in tool_args.items():
        tool_args[key] = swap(value)
