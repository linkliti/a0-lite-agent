### call_subordinate
delegate work outside your profile to a child agent; do your own profile's work yourself
give the child its role, goal, task and done criteria; it reports to you, not the user
continue a child with its `context_id` and `reset` false; a fresh child starts a new level
args: `message`; `profile`; `name`; `reset`; `context_id`; `attachments`
{{if current_profile}}your current profile: {{current_profile}}{{endif}}
{{if agent_profiles}}available profiles:
{{agent_profiles}}{{endif}}
