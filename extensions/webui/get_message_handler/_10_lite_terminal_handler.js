import {
  createActionButton,
  copyToClipboard,
} from "/components/messages/action-buttons/simple-action-buttons.js";
import { store as stepDetailStore } from "/components/modals/process-step-detail/step-detail-store.js";
import {
  buildDetailPayload,
  cleanStepTitle,
  drawProcessStep,
} from "/js/messages.js";

// a lite terminal step as a0lite's row: its state mark, the call in one line, and its time once that is slow

const SLOW = 10000;
const TICK = 500;
const STATES = {
  running: { icon: "hourglass_empty", tip: "running", cls: "lite-running" },
  background: {
    icon: "hourglass_empty",
    tip: "still running",
    cls: "lite-running",
  },
  done: { icon: "check_circle", tip: "done", cls: "lite-done" },
  failed: { icon: "error", tip: "failed", cls: "lite-failed" },
};
const timers = new WeakMap();

function stop(step) {
  const previous = timers.get(step);
  if (previous) {
    clearInterval(previous);
    timers.delete(step);
  }
}

export default function (extData) {
  if (extData.type !== "lite_terminal") return;
  extData.handler = drawLiteTerminal;
}

function drawLiteTerminal(log) {
  const kvps = log.kvps || {};
  const command = String(kvps.code ?? "");
  const output = String(log.content ?? "");
  const row = rowModel(log);
  const headerLabels = [
    kvps.runtime && { label: kvps.runtime, class: "tool-name-badge" },
    kvps.execution_destination && {
      label: kvps.execution_destination,
      class: "header-label",
    },
    kvps.session != null && {
      label: `Session ${kvps.session}`,
      class: "header-label",
    },
  ].filter(Boolean);
  const actionButtons = [
    createActionButton("detail", "", () =>
      stepDetailStore.showStepDetail(buildDetailPayload(log, { headerLabels })),
    ),
  ];
  if (command.trim()) {
    actionButtons.push(
      createActionButton("copy", "Command", () => copyToClipboard(command)),
    );
  }
  if (output.trim()) {
    actionButtons.push(
      createActionButton("copy", "Output", () => copyToClipboard(output)),
    );
  }
  const result = drawProcessStep({
    id: log.id,
    title: row.command,
    code: "EXE",
    kvps: {},
    content: log.content,
    contentClasses: ["terminal-output"],
    actionButtons,
    log,
  });
  decorate(result.step, row);
  return result;
}

function rowModel(log) {
  const kvps = log.kvps || {};
  const state = STATES[kvps.state] ? kvps.state : "running";
  const info = STATES[state];
  const running = state === "running" || state === "background";
  const started = Number(kvps.started) * 1000;
  const stamp = Number(kvps.now);
  // both stamps come from the server, so a browser clock that is off does not change the time
  const now = Number.isFinite(stamp) ? stamp * 1000 : Date.now();
  const elapsed = running ? now - started : Number(kvps.elapsed ?? 0) * 1000;
  return {
    ...info,
    running,
    elapsed,
    command: String(
      kvps.code || cleanStepTitle(log.heading) || "terminal",
    ).slice(0, 200),
    clock: clockText(elapsed),
  };
}

function clockText(ms) {
  if (!Number.isFinite(ms) || ms < SLOW) return "";
  const total = Math.floor(ms / 1000);
  const minutes = Math.floor(total / 60);
  return minutes ? `${minutes}m ${total % 60}s` : `${total}s`;
}

function decorate(step, row) {
  stop(step);
  if (!step) return;
  const title = step.querySelector(".step-title");
  if (!title) return;
  // the framework shines the newest title with a transparent fill, which would hide the command
  title.classList.remove("shiny-text");
  title.textContent = "";
  const wrap = document.createElement("span");
  wrap.className = "lite-row";
  const icon = document.createElement("x-icon");
  icon.classList.add("lite-state");
  icon.setAttribute("name", row.icon);
  icon.setAttribute("title", row.tip);
  const command = document.createElement("span");
  command.className = "lite-command";
  command.textContent = row.command;
  command.title = row.command;
  const clock = document.createElement("span");
  clock.className = "lite-clock";
  clock.textContent = row.clock;
  const state = document.createElement("span");
  state.className = "lite-sr";
  state.textContent = row.tip;
  wrap.append(icon, state, command, clock);
  title.appendChild(wrap);
  step.classList.remove("lite-running", "lite-done", "lite-failed");
  step.classList.add(row.cls);
  tick(step, clock, row);
}

function tick(step, clock, row) {
  stop(step);
  if (!row.running) return;
  const at = Date.now();
  const timer = setInterval(() => {
    if (!step.isConnected) {
      clearInterval(timer);
      timers.delete(step);
      return;
    }
    clock.textContent = clockText(row.elapsed + (Date.now() - at));
  }, TICK);
  timers.set(step, timer);
}
