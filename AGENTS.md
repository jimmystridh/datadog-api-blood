This is a Blood workspace: the package `datadog` and its `examples`.
Run `blood guide` for syntax/laws, `blood guide std` for typed stdlib signatures, and `blood guide list` for all topics.
Run `blood check` and `blood test` after edits (both auto-sync disk).

This is a port. `UPSTREAM.md` has the steps for adding an API module and for syncing with the Rust crate.
A test that carries the name of a Rust test (`test_monitors_api_list`) is a port of it; `upstream/sync.py` finds it by
that name. Give other tests a sentence as their name.
