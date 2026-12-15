from typing import Any, override

from helpers.extension import Extension


class LiteTerminalStep(Extension):
    @override
    def execute(self, ctx: dict[str, Any] | None = None, **kwargs: Any) -> None:
        # the streamed step text names no command: the step row already shows it
        if not isinstance(ctx, dict) or ctx.get("tool_name") != "terminal":
            return
        args = ctx.get("tool_args")
        calls = args.get("terminals") if isinstance(args, dict) else None
        count = len(calls) if isinstance(calls, list) and calls else 1
        ctx["step"] = f"Running {count} terminal{'' if count == 1 else 's'}..."
