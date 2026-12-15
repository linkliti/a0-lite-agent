from typing import Any, override

from helpers.extension import Extension
from usr.plugins.a0_lite.helpers.lite_terminal import kill_context_shells


class KillLiteShellsOnReset(Extension):
    @override
    def execute(self, data: dict[str, Any] | None = None, **kwargs: Any) -> None:
        args = (data or {}).get("args", ())
        context = args[0] if isinstance(args, tuple) and args else None
        if context:
            kill_context_shells(context)
