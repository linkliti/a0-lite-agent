# the lite terminal tool: a call runs one or several a0lite shells, each shown as a lite_terminal step

import asyncio
import time
import uuid
from typing import Any, cast, override

from helpers.errors import RepairableException
from helpers.log import Type
from helpers.strings import sanitize_string, truncate_text
from helpers.tool import Response, Tool, coerce_bool
from usr.plugins.a0_lite.helpers import lite_profile as lite
from usr.plugins.a0_lite.helpers import lite_terminal as core

MAX_TERMINALS = 8  # shells one call may start at once
STATES = {True: "done", False: "failed", None: "background"}


class Terminal(Tool):
    @override
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.logs: list[Any] = []

    @override
    async def execute(self, **kwargs: Any) -> Response:
        calls = self._calls()
        logs = self.logs or [self._log(call) for call in calls]
        tasks = [
            asyncio.ensure_future(self._run(call, log))
            for call, log in zip(calls, logs)
        ]
        results: list[Any] = []
        stop: BaseException | None = None
        try:
            pending = set(tasks)
            while pending and not stop:
                # a stop or an interrupt must reach the agent at once: the sibling calls are cancelled, not waited for
                done, pending = await asyncio.wait(
                    pending, return_when=asyncio.FIRST_EXCEPTION
                )
                for task in done:
                    error = _error(task)
                    if error is not None and (len(calls) == 1 or _stops(error)):
                        stop = error
            if stop:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
            for task in tasks:
                error = _error(task)
                results.append(error if error else task.result())
            if stop:
                raise stop
        finally:
            unfinished = [task for task in tasks if not task.done()]
            for task in unfinished:
                task.cancel()
            if unfinished:
                await asyncio.gather(*unfinished, return_exceptions=True)
        texts: list[str] = []
        for index, result in enumerate(results):
            if isinstance(result, BaseException):
                if not isinstance(result, Exception):
                    raise result  # a SystemExit or a KeyboardInterrupt is not a failed session text
                # a call that fails does not cut the others short; its row shows the failure
                texts.append(f"[The call failed: {core.clean(str(result)).strip()}]")
                logs[index].update(
                    content=texts[-1],
                    kvps={**dict(logs[index].kvps or {}), "state": "failed"},
                )
            else:
                texts.append(result)
        if len(texts) == 1:
            return Response(message=texts[0], break_loop=False)
        joined = "\n\n".join(
            f"[session {call['session']}]\n{text}" for call, text in zip(calls, texts)
        )
        return Response(message=core.shorten(joined), break_loop=False)

    @override
    def get_log_object(self) -> Any:
        self.logs = [self._log(call) for call in self._calls()]
        return self.logs[0]

    @override
    async def after_execution(self, response: Response, **kwargs: Any) -> None:
        log = getattr(self, "log", None)
        self.agent.hist_add_tool_result(
            self.name,
            sanitize_string(response.message.strip()),
            id=log.id if log else "",
            **(response.additional or {}),
        )

    def _calls(self) -> list[dict[str, Any]]:
        args: Any = self.args
        raw = args.get("terminals")
        if raw is None:
            raw = [args]
        if (
            not isinstance(raw, list)
            or not raw
            or not all(isinstance(item, dict) for item in raw)
        ):
            raise RepairableException("`terminals` must be a list of terminal calls")
        if len(raw) > MAX_TERMINALS:
            raise RepairableException(
                f"`terminals` takes at most {MAX_TERMINALS} calls"
            )
        return [self._call(item) for item in raw]

    def _call(self, item: dict[str, Any]) -> dict[str, Any]:
        return {
            "command": str(item.get("command") or ""),
            "input": str(item.get("input") or ""),
            "reset": coerce_bool(item.get("reset"), False),
            "session": _session(item.get("session")),
            "background": coerce_bool(item.get("background"), False),
        }

    def _log(self, call: dict[str, Any]) -> Any:
        from helpers.secrets import get_secrets_manager

        # masked before it is cut: a value that straddles the cut would be no value the masker knows
        shown = get_secrets_manager(self.agent.context).mask_values(
            lite.flat(call["command"] or call["input"] or self.name)
        )
        return self.agent.context.log.log(
            type=cast(Type, cast(object, "lite_terminal")),
            heading=truncate_text(shown, 200),
            content="",
            kvps={
                "runtime": "terminal",
                "code": truncate_text(shown, 200),
                "session": call["session"],
                "destination": "local",
                "execution_destination": "Agent Zero system",
                "state": "running",
                "started": time.time(),
                "now": time.time(),
            },
            id=str(uuid.uuid4()),
        )

    async def _run(self, call: dict[str, Any], log: Any) -> str:
        from helpers.secrets import get_secrets_manager

        masker = get_secrets_manager(self.agent.context)

        def finish(text: str) -> str:
            # masked before it is cut: a value that straddles the cut would be no value the masker knows
            return core.shorten(masker.mask_values(text))

        began = time.time()
        kvps = dict(log.kvps or {})
        shown = str(kvps.get("code") or self.name)
        prefix = f"bash>{truncate_text(shown, 100)}\n\n"
        last = 0.0

        async def on_update(text: str) -> None:
            nonlocal last
            now = time.monotonic()
            if (
                now - last < 0.2
            ):  # what a busy command prints is shown at most five times a second
                return
            last = now
            shown = finish(text)
            log.update(
                content=prefix + shown,
                kvps={**kvps, "state": "running", "now": time.time()},
            )
            await self.set_progress(shown)

        async def on_tick() -> None:
            nonlocal last
            now = time.monotonic()
            if (
                now - last >= 1.0
            ):  # a silent command still tells the row what time it is
                last = now
                log.update(kvps={**kvps, "state": "running", "now": time.time()})
            await self.agent.handle_intervention()

        try:
            await self.agent.handle_intervention()
            log.update(content=prefix)
            text, ok = await core.run(
                self.agent,
                on_update=on_update,
                tick=on_tick,
                finish=finish,
                **call,
            )
        except BaseException:
            log.update(kvps={**kvps, "state": "failed", "elapsed": time.time() - began})
            raise
        log.update(
            content=prefix + text,
            kvps={**kvps, "state": STATES[ok], "elapsed": time.time() - began},
        )
        core.ensure_watcher(self.agent)
        if ok is None:
            shell = core.shells_of(self.agent).get(call["session"])
            if shell:

                def on_end(text: str, ok: bool | None) -> None:
                    # the row of a background call shows its end, when the watcher sees it
                    log.update(
                        content=prefix + finish(text),
                        kvps={
                            **kvps,
                            "state": STATES[ok],
                            "elapsed": time.time() - began,
                        },
                    )

                shell.on_end = on_end
        return text


def _error(task: asyncio.Task[str]) -> BaseException | None:
    # what a finished task holds: its exception, or a cancellation, which has none to read
    return asyncio.CancelledError() if task.cancelled() else task.exception()


def _stops(error: BaseException) -> bool:
    # an interrupt or a stop that must reach the agent
    return type(error).__name__ in ("InterventionException", "HandledException")


def _session(value: Any) -> int:
    if value is None or value == "":
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        raise RepairableException("`session` must be a number") from None
