### parallel
run independent tool calls at once, or await, collect or cancel background jobs
each `tool_calls` item is `{"tool_name": "...", "tool_args": {...}}`; never nest `parallel`
use it only for independent work; `response` stays a top-level call; goal calls stay in the owning chat
terminal session numbers are isolated per job; use sequential calls for persistent sessions
args: `tool_calls`; `job_ids`; `action` start, await, collect or cancel; `wait`; `timeout`
