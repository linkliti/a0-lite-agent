import datetime
from typing import Any, override

from helpers.extension import Extension
from usr.plugins.a0_lite.helpers.lite_terminal import folder


class LiteCwdDate(Extension):
    @override
    async def execute(
        self, system_prompt: list[str] | None = None, **kwargs: Any
    ) -> None:
        if not self.agent or system_prompt is None:
            return
        system_prompt.append(
            f"<cwd>\nWorking directory, your shell starts here: {folder(self.agent)}\n</cwd>"
        )
        system_prompt.append(
            f"<date>\nToday is {datetime.date.today().isoformat()}.\n</date>"
        )
