from typing import Any, override

from agent import LoopData
from helpers.extension import Extension

DROPPED = ("agent_info", "current_datetime")  # what the core adds at _60 and _70


class LiteDropExtras(Extension):
    @override
    async def execute(self, loop_data: LoopData | None = None, **kwargs: Any) -> None:
        if loop_data is None:
            return
        for key in DROPPED:
            loop_data.extras_temporary.pop(key, None)
