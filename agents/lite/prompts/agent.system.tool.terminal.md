### terminal
persistent bash per session, starts in cwd
batch related steps. parallel calls need distinct sessions. sample large inputs, compute in shell, filter output
if still running, same session with no command to wait, input to answer (\u0003 for Ctrl+C), reset to end
background notifies on completion, ends with agent. detach services with nohup
args: `command` or input, one per call; `reset`; `session` 0; `background`; or `terminals`: up to 8 calls, run at once; at most 8 sessions stay open
