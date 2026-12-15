### memory
durable recall and storage; episodes are dated notes written automatically
actions: `load` by meaning and metadata, `save` returns an id, `delete` by ids, `forget` by match
`threshold` is similarity 0 to 1; `filter` is a metadata expression like `area=='main'`; area `episodes` holds the dated notes
when a fact changes: load it, forget the old one, save one complete current version
args: `action`; `query`; `text`; `ids`; `area`; `threshold`; `limit`; `filter`
