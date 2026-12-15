# the terminal tool's core: bash sessions in pseudo-terminals, ported from agent zero lite

import asyncio
import codecs
import contextlib
import os
import pty
import re
import secrets
import shlex
import signal
import tempfile
import termios
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from helpers.errors import RepairableException
from usr.plugins.a0_lite.helpers import lite_profile as lite

TIMES = {"run": (30, 30, 240, 2), "wait": (120, 60, 600, 2)}
TIMEOUT_HINT = "Same session, omit command. Wait by default, background=true to notify on completion, reset=true to kill session."
GRACE = 1
LIMIT = 20_000
MAX_SHELLS = 8  # sessions one agent keeps open at once
SHOWN = 100  # characters of a command in the list of sessions
HEAD = "#   BG  Time      Command"  # of that list
DIALOG = re.compile(r":\s*$|\?\s*$")  # an unfinished line that asks
CONFIRM = re.compile(r"y/n|yes/no", re.IGNORECASE)  # a finished line that asks
CODES = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]|[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f]"
)
SHELLS_KEY = "_lite_terminal_shells"
LOCKS_KEY = "_lite_terminal_locks"
WATCH_KEY = "_lite_terminal_watch"
NOTICE_KEY = "_lite_terminal_notices"
COMPACT_KEY = "_lite_terminal_compaction"

Update = Callable[[str], Awaitable[None]]
Tick = Callable[[], Awaitable[None]]


def clean(text: str) -> str:
    # terminal output as plain text: without control codes, and of a redrawn line only its last state
    return "\n".join(
        line.rstrip("\r").rsplit("\r", 1)[-1]
        for line in CODES.sub("", text).split("\n")
    )


def shorten(text: str) -> str:
    # a text of at most LIMIT characters: of a longer one the start and the end
    half = LIMIT // 2
    return (
        text
        if len(text) <= LIMIT
        else f"{text[:half]}\n[... output shortened ...]\n{text[-half:]}"
    )


def spawn(marker: str, folder: str) -> tuple[list[str], dict[str, str]]:
    # what a session runs, and its environment: a bash whose prompt is `marker`, the exit code and `]`
    env = os.environ | {
        "PS2": "",
        "HISTFILE": "/dev/null",
        "PAGER": "cat",
        "GIT_PAGER": "cat",
    }
    # bash drops PS1 from the environment of a shell that runs no command, so it is set on the way in
    script = 'cd -- "$1" && PS1="$2" exec bash --noprofile --norc --noediting'
    return ["bash", "-c", script, "bash", folder, marker + "$?]"], env


def folder(agent: Any) -> str:
    # the project folder of the chat, or the workdir when no project is selected
    from helpers import files, projects, settings

    name = projects.get_context_project_name(agent.context)
    path = (
        projects.get_project_folder(name)
        if name
        else settings.get_settings().get("workdir_path")
    )
    return files.fix_dev_path(path) if path else os.getcwd()


def cwd(agent: Any) -> str:
    # where a shell starts; it is made when it is missing
    start = folder(agent)
    os.makedirs(start, exist_ok=True)
    return start


class Shell:
    # a bash in a pseudo-terminal; it is busy from a command until its prompt comes back

    prompt: re.Pattern[str]
    marker: re.Pattern[str]
    script: Path
    raw: str
    pending: str
    text: str
    busy: bool
    status: str
    code: int | None
    started: bool
    on_end: Callable[[str, bool | None], None] | None = (
        None  # told when a background command ends
    )
    background: bool
    closed: bool
    command: str
    since: float
    pid: int
    master: int
    outbox: bytes
    mask: Callable[[str], str] | None
    decode: Callable[..., str]
    loop: asyncio.AbstractEventLoop

    def __init__(self, folder: str, mask: Callable[[str], str] | None = None) -> None:
        marker = f"[a0:{secrets.token_hex(4)}:"
        self.prompt = re.compile(re.escape(marker) + r"(\d+)\]$")
        self.marker = re.compile(re.escape(marker) + r"\d+\]")
        with tempfile.NamedTemporaryFile(
            prefix="a0lite-", suffix=".sh", delete=False
        ) as script:
            self.script = Path(script.name)
        self.raw = self.pending = self.text = ""
        self.busy, self.status, self.code = True, "0", None
        self.started = False
        self.background = False
        self.closed = False
        self.command, self.since = "", 0.0
        self.outbox = b""
        self.mask = mask
        argv, env = spawn(marker, folder)
        try:
            self.master, self.pid = self.open(argv, env)
        except BaseException:
            self.script.unlink(missing_ok=True)
            raise
        self.decode = codecs.getincrementaldecoder("utf-8")("replace").decode
        self.loop = asyncio.get_running_loop()
        self.loop.add_reader(self.master, self.receive)

    def open(self, argv: list[str], env: dict[str, str]) -> tuple[int, int]:
        # the shell as a session of its own on a new pseudo-terminal; no fork, so the server's threads are safe
        master, slave = pty.openpty()
        try:
            mode = termios.tcgetattr(slave)
            mode[3] &= ~termios.ECHO
            termios.tcsetattr(slave, termios.TCSANOW, mode)
            termios.tcsetwinsize(slave, (25, 80))
            actions = [
                (os.POSIX_SPAWN_DUP2, slave, 0),
                (os.POSIX_SPAWN_DUP2, slave, 1),
                (os.POSIX_SPAWN_DUP2, slave, 2),
                (os.POSIX_SPAWN_CLOSE, slave),
                (os.POSIX_SPAWN_CLOSE, master),
            ]
            pid = os.posix_spawnp(argv[0], argv, env, file_actions=actions, setsid=True)
        except BaseException:
            os.close(slave)
            os.close(master)
            raise
        os.close(slave)
        os.set_blocking(master, False)
        return master, pid

    def receive(self) -> None:
        if self.closed:
            return
        try:
            data = os.read(self.master, 65536)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        self.raw += self.decode(data)
        if not data:
            with contextlib.suppress(Exception):
                self.loop.remove_reader(self.master)

    def send(self, text: str) -> None:
        # a pseudo-terminal takes a write in pieces: what does not fit now goes out as the shell reads
        self.outbox += text.encode()
        self.flush()

    def flush(self) -> None:
        while self.outbox and not self.closed:
            try:
                written = os.write(self.master, self.outbox)
            except BlockingIOError:
                self.loop.add_writer(self.master, self.flush)
                return
            except OSError:
                break
            if not written:
                self.loop.call_later(0.05, self.flush)
                return
            self.outbox = self.outbox[written:]
        self.outbox = b""
        with contextlib.suppress(Exception):
            self.loop.remove_writer(self.master)

    def settle(self, text: str) -> str:
        # a prompt ends the command: its status is kept, and no marker is ever shown
        if found := self.prompt.search(text):
            self.busy, self.status = False, found[1]
        return self.marker.sub("", text)

    def absorb(self) -> bool:
        # take in what arrived: whole lines are kept for the model; true when anything came
        came, self.raw = self.raw, ""
        *lines, self.pending = (self.pending + came).split("\n")
        if lines:
            kept = [self.settle(clean(line)) + "\n" for line in lines]
            self.text = shorten(self.hidden(self.text + "".join(kept)))
        self.pending = self.settle(clean(self.pending))
        if len(self.pending) > LIMIT:
            self.pending = shorten(self.hidden(self.pending))
        return bool(came)

    def hidden(self, text: str) -> str:
        # a value is masked before a cut: a cut through it leaves a fragment the masker no longer knows
        return self.mask(text) if self.mask else text

    def exited(self) -> int | None:
        # the exit code of the shell once it is gone
        if self.code is None:
            try:
                pid, status = os.waitpid(self.pid, os.WNOHANG)
            except ChildProcessError:
                self.code = -1
            else:
                self.code = os.waitstatus_to_exitcode(status) if pid else None
        return self.code

    def _kill(self) -> None:
        # a shell that ignored the hang-up is killed; it is reaped when its end is next looked for
        if self.exited() is None:
            with contextlib.suppress(OSError):
                os.kill(self.pid, signal.SIGKILL)

    def close(self) -> None:
        # end the shell at once, without waiting on the loop: it hangs up and is killed shortly after, and what runs in the foreground is told to hang up, so a service detached with nohup survives
        if self.closed:
            return
        self.closed = True
        job = None
        with contextlib.suppress(OSError):
            job = os.tcgetpgrp(self.master)
        with contextlib.suppress(OSError):
            os.kill(self.pid, signal.SIGHUP)
        with contextlib.suppress(RuntimeError):
            self.loop.call_later(0.1, self._kill)
        if job:
            with contextlib.suppress(OSError):
                os.killpg(job, signal.SIGHUP)
        self.outbox = b""
        with contextlib.suppress(Exception):
            self.loop.remove_writer(self.master)
        with contextlib.suppress(Exception):
            self.loop.remove_reader(self.master)
        with contextlib.suppress(OSError):
            os.close(self.master)
        self.script.unlink(missing_ok=True)


async def follow(
    shell: Shell,
    mode: str,
    on_update: Update | None = None,
    tick: Tick | None = None,
    finish: Callable[[str], str] | None = None,
) -> str:
    # collect output until the command ends or it is time to hand control back; the text for the model
    first, between, total, dialog = TIMES[mode]
    start = last = time.monotonic()
    got = False
    while True:
        now = time.monotonic()
        if shell.absorb():
            last, got = now, True
            if on_update:
                await on_update(shell.text)
        tail = clean(shell.pending)
        asks = DIALOG.search(tail.strip()) or CONFIRM.search(
            shell.text.strip().rpartition("\n")[2]
        )
        if not shell.busy:
            note = "" if shell.status == "0" else f"[exit code {shell.status}]"
        elif (code := shell.exited()) is not None:
            note = f"[The shell exited with code {code}. The next command starts a new one.]"
        elif now - start > total:
            note = f"[Still running after {total}s. {TIMEOUT_HINT}]"
        elif not got and now - start > first:
            note = f"[No output for {first}s. {TIMEOUT_HINT}]"
        elif got and now - last > between:
            note = f"[No new output for {between}s. {TIMEOUT_HINT}]"
        elif got and now - last > dialog and asks:
            note = '[It seems to wait for an answer. Type one with `input` alone, "\\n" for Enter, or call without arguments to wait if it does not.]'
        else:
            if tick:
                await tick()
            await asyncio.sleep(0.05)
            continue
        raw = (shell.text + tail).strip("\n")
        result, shell.text, shell.pending = (
            finish(raw) if finish else shorten(shell.hidden(raw)),
            "",
            "",
        )
        return f"{result}\n{note}".strip() or "[no output]"


def _ok(shell: Shell) -> bool | None:
    # how a call ended, as a0lite tells it: well, badly, or still going on
    if not shell.busy:
        return shell.status == "0"
    code = shell.exited()
    return None if code is None else code == 0


async def call(
    shell: Shell,
    command: str,
    input: str,
    reset: bool,
    background: bool = False,
    on_update: Update | None = None,
    tick: Tick | None = None,
    finish: Callable[[str], str] | None = None,
) -> tuple[str, bool | None]:
    # one call in a shell that no other call is using
    if not shell.started:
        await follow(shell, "run", on_update, tick, finish)
        shell.started = True
    shell.absorb()
    if command and shell.busy:
        return (
            "[A command is still running in this session: answer it with `input` alone, wait for it by calling without arguments, or reset.]",
            False,
        )
    if command:
        shell.script.write_text(command + "\n", encoding="utf-8")
        shell.send(f". {shlex.quote(str(shell.script))}\n")
    elif input:
        shell.send(input.removesuffix("\\n").removesuffix("\n") + "\n")
    elif not shell.busy and not (shell.text + shell.pending).strip():
        return (
            "[The session was reset.]"
            if reset
            else "[Nothing is running in this session.]"
        ), True
    if not shell.busy and (command or input):
        shell.busy, shell.command, shell.since = (
            True,
            command or input,
            time.monotonic(),
        )
    shell.background = shell.background or background and shell.busy
    try:
        if background:
            text = await asyncio.wait_for(
                follow(shell, "run", on_update, tick, finish), GRACE
            )
        else:
            text = await follow(
                shell, "run" if command or input else "wait", on_update, tick, finish
            )
        return text, _ok(shell)
    except TimeoutError:
        return "[Running in the background. A message comes when it ends.]", None
    except BaseException as error:
        if (
            type(error) is asyncio.CancelledError
            or type(error).__name__ == "InterventionException"
        ):
            shell.send("\x03")  # ctrl+c for what runs, unlike a0lite's empty write
            shell.absorb()
        raise
    finally:
        shell.background = shell.background and shell.busy and shell.exited() is None


async def run(
    agent: Any,
    command: str = "",
    input: str = "",
    reset: bool = False,
    session: int = 0,
    background: bool = False,
    on_update: Update | None = None,
    tick: Tick | None = None,
    finish: Callable[[str], str] | None = None,
) -> tuple[str, bool | None]:
    # the shell of a session number, made anew when it is reset or gone; a reset waits for the call on that session
    if command and input:
        raise RepairableException(
            "one call takes either `command` or `input`, not both: run the command, then answer its question with `input` alone"
        )
    shells = shells_of(agent)
    async with locks_of(agent)[session]:
        shell = shells.get(session)
        if (
            shell
            and shell.on_end
            and (reset or not shell.busy or shell.exited() is not None)
        ):
            # a row that still waits for its end is closed before this call takes the shell
            text = (
                "[The session was reset.]"
                if reset
                else await follow(shell, "run", finish=finish)
            )
            shell.on_end(text, False if reset else _ok(shell))
            shell.on_end = None
        if shell and (reset or shell.exited() is not None):
            shell.close()
            del shells[session]
            shell = None
        if not shell and not (command or input):
            # a session without a shell is not given one just to be told that nothing runs in it
            return (
                "[The session was reset.]"
                if reset
                else "[Nothing is running in this session.]"
            ), True
        if not shell:
            _drop_dead(shells, locks_of(agent))
            if len(shells) >= MAX_SHELLS:
                raise RepairableException(
                    f"at most {MAX_SHELLS} sessions stay open: reuse one, or reset it first"
                )
            shell = shells[session] = Shell(cwd(agent), _masker(agent))
        text, ok = await call(
            shell, command, input, reset, background, on_update, tick, finish
        )
        if shell.on_end and (not shell.busy or shell.exited() is not None):
            # this call followed the command to its end: the row that waited for it shows the end now
            shell.on_end(text, ok)
            shell.on_end = None
        return text, ok


def shells_of(agent: Any) -> dict[int, Shell]:
    shells = agent.get_data(SHELLS_KEY)
    if not isinstance(shells, dict):
        shells = {}
        agent.set_data(SHELLS_KEY, shells)
    return shells


def locks_of(agent: Any) -> dict[int, asyncio.Lock]:
    # one lock per session number, made when a session number is first used, so a session is reset, used and read by one call at a time
    locks = agent.get_data(LOCKS_KEY)
    if not isinstance(locks, dict):
        locks = defaultdict(asyncio.Lock)
        agent.set_data(LOCKS_KEY, locks)
    return locks


def agents_of(context: Any) -> list[Any]:
    # the chat's first agent and its chain of subordinates
    from agent import Agent

    agents = []
    agent = context.agent0
    while agent:
        agents.append(agent)
        agent = agent.get_data(Agent.DATA_NAME_SUBORDINATE)
    return agents


def _masker(agent: Any) -> Callable[[str], str]:
    # the secrets manager of the agent's chat, as a function of one text
    from helpers.secrets import get_secrets_manager

    return get_secrets_manager(agent.context).mask_values


def _finisher(agent: Any) -> Callable[[str], str]:
    # masked before it is cut: a value that straddles the cut is no value the masker knows
    mask = _masker(agent)
    return lambda text: shorten(mask(text))


async def ended(agent: Any) -> list[str]:
    # a message for the agent from every background session that ended, with its output as a call would have returned it; a step row that waits for its end is closed either way
    texts = []
    shells = agent.get_data(SHELLS_KEY)
    if not isinstance(shells, dict):
        return texts
    for number, shell in list(shells.items()):
        shell.absorb()
        if not _waiting(shell):
            continue
        async with locks_of(agent)[number]:
            if not _waiting(shell):
                continue
            background = shell.background
            shell.background = False
            if background:
                text = await follow(shell, "run", finish=_finisher(agent))
                texts.append(
                    f"[system] Background session {number} has finished\n{text}"
                )
            else:
                # the output of a call that was handed back stays in the shell for the model's next call
                text = _finisher(agent)((shell.text + clean(shell.pending)).strip("\n"))
            if shell.on_end:
                shell.on_end(text or "[no output]", _ok(shell))
                shell.on_end = None
    return texts


def _waiting(shell: Shell) -> bool:
    # a shell whose end is still to be seen: one in the background, or one whose step row waits for it
    return bool(shell.background or shell.on_end) and (
        not shell.busy or shell.exited() is not None
    )


def _drop_dead(shells: dict[int, Shell], locks: dict[int, asyncio.Lock]) -> None:
    # exited shells that no call and no step row waits for no longer hold a session number
    for number, old in list(shells.items()):
        if old.exited() is None or old.on_end or old.background:
            continue
        if locks[number].locked():
            continue
        old.close()
        del shells[number]


def span(seconds: float) -> str:
    # how long a command has run, as the list of sessions shows it
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes}m {seconds}s" if minutes else f"{seconds}s"


def running(shells: dict[int, Shell]) -> dict[int, Shell]:
    # the sessions in which a command runs, by number
    for shell in shells.values():
        shell.absorb()
    return {
        number: shell
        for number, shell in sorted(shells.items())
        if shell.started and shell.busy and shell.exited() is None
    }


def listing(
    shells: dict[int, Shell], mask: Callable[[str], str] | None = None
) -> list[str]:
    # the running sessions as a table under HEAD: number, background mark, time, command on one line; a command is masked before it is cut
    rows = []
    for number, shell in running(shells).items():
        text = lite.flat(shell.command)
        if mask:
            text = mask(text)
        lead = (
            f" {'NY'[shell.background]:<3} {span(time.monotonic() - shell.since):<9} "
        )
        shown = text if len(text) <= SHOWN else text[:SHOWN] + "…"
        rows.append(f"{number:<3}" + lead + shown)
    return [HEAD] * bool(rows) + rows


def remind(agent: Any) -> None:
    # a summary that replaced the history cannot name the sessions that still run: the table follows it
    history = agent.history
    seen = agent.get_data(COMPACT_KEY)
    agent.set_data(COMPACT_KEY, history.counter)
    if seen is None or history.counter >= seen:
        return
    if not (rows := listing(shells_of(agent), _masker(agent))):
        return
    messages = history.all_messages()
    if not messages or not isinstance(messages[0].content, str):
        return
    messages[0].content += "\n\nterminal sessions still running:\n" + "\n".join(rows)
    messages[0].tokens = messages[0].calculate_tokens()


def deliver(context: Any, agent: Any, text: str) -> None:
    # a finished background session reaches the agent that owns it, in its turn, or starts one when the chat is idle
    context.log.log(
        type="info", heading="Background terminal", content=text.partition("\n")[0]
    )
    if context.is_running():
        notices = agent.get_data(NOTICE_KEY) or []
        notices.append(text)
        agent.set_data(NOTICE_KEY, notices)
        return
    from agent import UserMessage

    context.communicate(UserMessage(message=text))


def take_notices(agent: Any) -> list[str]:
    # the notices an agent may read now: its own, and those of its subordinates, which wait for it once they are done
    from agent import Agent

    texts = []
    while agent:
        waiting = agent.get_data(NOTICE_KEY)
        if waiting:
            texts.extend(waiting)
            agent.set_data(NOTICE_KEY, [])
        agent = agent.get_data(Agent.DATA_NAME_SUBORDINATE)
    return texts


async def watch(context: Any) -> None:
    # between and during turns: when a background session ends, the agent is told; it ends when none runs
    while True:
        await asyncio.sleep(0.5)
        running = False
        for agent in agents_of(context):
            shells = agent.get_data(SHELLS_KEY)
            if not isinstance(shells, dict):
                continue
            for text in await ended(agent):
                deliver(context, agent, text)
            # looked at after the notices: a session that went to the background meanwhile keeps the watch alive
            running = running or any(
                shell.background or shell.on_end for shell in shells.values()
            )
        if not running:
            return


def ensure_watcher(agent: Any) -> None:
    context = agent.context
    task = context.get_data(WATCH_KEY)
    if task and not task.done():
        return
    context.set_data(WATCH_KEY, asyncio.create_task(watch(context)))


def kill_context_shells(context: Any) -> None:
    # shells end with the chat they belong to
    task = context.get_data(WATCH_KEY)
    if task and not task.done():
        task.cancel()
    context.set_data(WATCH_KEY, None)
    for agent in agents_of(context):
        shells = agent.get_data(SHELLS_KEY)
        if isinstance(shells, dict):
            while shells:
                shells.popitem()[1].close()
        agent.set_data(SHELLS_KEY, None)
        agent.set_data(LOCKS_KEY, None)
        agent.set_data(NOTICE_KEY, None)
        agent.set_data(COMPACT_KEY, None)
