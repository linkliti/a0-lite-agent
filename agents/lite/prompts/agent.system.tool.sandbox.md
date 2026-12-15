### sandbox
manage PRoot sandboxes and their images
actions: sandbox `list`, `inspect`, `doctor`, `create`, `start`, `stop`, `save`, `cleanup`, `delete`; image `images`, `pull_image`, `inspect_image`, `cleanup_images`, `delete_image`
run code inside one with `code_execution_tool` and its `destination`; `/shared` is visible to every sandbox
save results outside a sandbox before deleting it; `confirm` true is required for deletions
args: `action`; `name`; `sandbox_type` temporary or permanent; `network` host or none; `image`; `mounts`; `confirm`
