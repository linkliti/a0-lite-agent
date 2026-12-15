import json
from typing import Any, override

from helpers.extension import Extension


class InitialMessage(Extension):
    # same file name as the core's extension: lite shows the greeting in the UI only
    @override
    def execute(self, **kwargs: Any) -> None:
        if not self.agent or self.agent.context.log.logs:
            return
        # nothing goes into history, so the model and chat naming never see this turn
        self.agent.context.log.log(
            type="response",
            content=_greeting(self.agent),
            finished=True,
            update_progress="none",
        )


def _greeting(agent: Any) -> str:
    try:
        return json.loads(agent.read_prompt("fw.initial_message.md"))["tool_args"][
            "text"
        ]
    except (json.JSONDecodeError, KeyError, TypeError):
        return "Hello! How can I help you?"
