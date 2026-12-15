from typing import Any, override

from agent import UserMessage
from helpers.extension import Extension
from usr.plugins.a0_lite.helpers import lite_terminal as core


class LiteTerminalNotices(Extension):
    @override
    async def execute(self, loop_data: Any = None, **kwargs: Any) -> None:
        if not self.agent:
            return
        for text in core.take_notices(self.agent):
            self.agent.hist_add_user_message(UserMessage(message=text))
        core.remind(self.agent)
