from typing import Any, override

from helpers.extension import Extension
from usr.plugins.a0_lite.helpers import lite_profile as lite


class LiteSecretsIncluded(Extension):
    @override
    async def execute(
        self, tool_args: dict[str, Any] | None = None, **kwargs: Any
    ) -> None:
        lite.replace_tool_secrets(self.agent, tool_args)
