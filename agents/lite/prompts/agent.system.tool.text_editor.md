### text_editor
read, write or patch text and Markdown files with numbered lines; rejects binary
`destination` picks the filesystem: same as code execution for sandbox files, `host` for the connected computer, `local` for A0 files
read: `path`, optional `line_from`, `line_to`; no range reads the first {{default_line_count}} lines
write: `path`, `content`; creates folders and overwrites the file
patch: `path` plus one of `old_text`+`new_text`, `patch_text`, or `edits` [{from, to, content}]; read the lines first
args: `action` read, write or patch; `path`; `content`; `line_from`; `line_to`; `old_text`; `new_text`; `patch_text`; `edits`; `destination`; `open_in_canvas`
