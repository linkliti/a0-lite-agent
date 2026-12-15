### code_execution_tool
run terminal, python or nodejs code; `output` polls a running session
a project chat runs in its own sandbox as `default`; for ad hoc work create a named temporary sandbox and reuse it
keep one `destination` and `session` for a call, its polls, its input and its reset
split long work: inspect, prepare, run, verify; log builds and servers, poll with `output`
never claim success from a timeout or partial output; stop processes you started
args: `runtime` terminal, python, nodejs or output; `code`; `session` 0; `destination`; `reset`
