# Upstream

| | |
|---|---|
| Repository | https://github.com/jimmystridh/datadog-mcp, folder `datadog-api` |
| Version | 0.2.0 (crates.io has 0.1.1, which is older) |
| Commit | **None yet.** The source was an uncommitted working tree on top of `9cc3d8468c01a0253c2549bb82ff86c2014afbff` |
| Ported | 2026-12-24 |

The commit alone does not contain what was ported: the working tree adds 16 API modules and the shared request layer,
and it corrects the mistakes that this port found in the crate.
`upstream/snapshot.json` therefore has the SHA-256 of all 60 files, the public API with the Blood counterpart of every
item, and every test with its Blood test or the reason for having none.

## Sync with the Rust crate

1. Compare. Exit status 1 means that something differs.

   ```sh
   uv run --no-project upstream/sync.py --check --source PATH_TO_DATADOG_MCP   # a folder
   uv run --no-project upstream/sync.py --check --ref main                     # a commit, tag or branch
   ```

   `--ref` clones the repository with your own Git access. Add `--repository PATH` to use a clone that you have.

   Once the working tree is committed, run it with that commit. If it reports no drift, the commit is what was ported:
   record it with `--write --ref COMMIT` and update the table above. Until then, `--ref 9cc3d84` reports drift.
2. Port each change that it lists, with its tests. A ported test has the name of the Rust test.
3. Run `--write` with the same source. It keeps the mapping, and it finds ported tests by their names.
4. The output now lists each new item without a counterpart as a mapping fault. In `upstream/snapshot.json`, give it
   `"blood": "datadog.module.name"`, or `"reason": "..."` if it has no counterpart.
5. Run `blood check`, `blood lint`, `blood test`, and `--check` again.

## Add an API module

1. Add `apis/NAME.blood` with `namespace datadog.NAME`, and one function per endpoint:

   ```blood
   priv const WIDGETS: str = "/api/v2/widgets"

   pub fn get(widget_id: str) -> std.json.Value needs { datadog.Client } fails { datadog.Error } {
       datadog.Client.get(datadog.endpoint(WIDGETS, widget_id)?)?
   }
   ```

   `datadog.endpoint` encodes an ID and refuses an empty one. `json_api_document`, `json_api_update` and
   `json_api_references` make JSON:API bodies. `EventSearch` and `EventAggregation` are the bodies of the event APIs.
   Use `Client.post_search` for a POST that only reads; it is retried, and `Client.post` is not.
2. For a typed answer, return a struct with `@derive(std.Json)` in place of `std.json.Value`. Make members `Option` with
   `= .None`. Unknown members are skipped.
3. Add `apis/NAME_tests.blood`. `datadog.testkit.answer_all("{}")` answers everything, and `datadog.testkit.sent()` gives
   method, path, query and body of every request. `apis/network_tests.blood` is a short example.
4. If Datadog marks the endpoint as unstable, add its path to `unstable_operations` in `Config.new`.
5. Add the name to the table in `README.md`, and the mapping to `upstream/snapshot.json` as in the sync steps.

Nothing else has a list of modules.

## Coverage

All 33 API modules with all their functions, the client, configuration, credentials, pagination, rate limiting,
timestamps, resource documents and models are ported. So are the four examples.

Of 172 tests, 167 are ported. These five have no counterpart:

| Test | Reason |
|---|---|
| `test_error_debug` | Blood has one text form, `std.Show`, where Rust has Display and Debug |
| `test_error_is_send_sync`, `test_client_is_send_sync` | Blood has no `Send` or `Sync` to assert; the compiler checks what tasks share |
| `test_client_is_cloneable` | The client is a service that a layer provides, not a value |
| `test_traces_api_creation` | It only constructs `TracesApi`, and there is no such object |

Most of the 16 newest modules have no tests upstream. Their tests here are new: they check method, path, query and body
of every function. The requests were compared with Datadog's OpenAPI documents in `datadog-api-client-python` at
`305059ce4bb822964580a3f389ce6a70da420900`.

Not ported:

- **The keyring on Linux and Windows.** There is no Blood package for Secret Service or Credential Manager.
- **Writing to the macOS keychain.** Apple's `security` tool takes the secret as an argument, which other processes can
  see. `store_in_keyring` fails and says which command to run. Another `Keyring` layer can store it.
- **`benches/serialization.rs`.** It measures serde and the Rust timestamps.
- **`Error::IoError`.** The Rust crate never raises it.

Never run: `Keyring.MacOs` against a real keychain (its tests stub the process), and any request to Datadog.

## Mistakes found by the port

The first version of this port corrected mistakes in the crate. They are now corrected in the crate too, with tests of
the same names, so none is a difference any more. Its changelog lists them under "Fixed".

A few corrections have another form here:

| Subject | Rust crate | Here |
|---|---|---|
| Number of cores of a host | Read as `cpuCores` or `cpu_cores`, written as `cpu_cores` | Read as either, written as `cpuCores` |
| A Synthetics test without a message | `message` is an `Option`; `None` is sent as `""` | `message` is text, `""` by default |
| Time in the rate limiter | Fractions of a millisecond, as `f64` | Whole nanoseconds |

## Kept as it is

- Jitter is added after the limit (`RetryPolicy::backoff` in `src/client.rs`), so a wait can be up to 25% longer than `max_backoff_ms`.
  This is an open decision in the crate.
- An endpoint counts as unstable when its path contains one of `unstable_operations`.
- An unknown value of a Synthetics enum is a decoding error. Other models keep such values as text.
- `/api/v1/service_dependencies`, `/monitor/bulk_resolve` and `/api/v1/logs-analytics/list` are not in the spec. They are
  sent as in the source.

## Other differences

- A widget of an unknown type keeps its JSON, in `widgets.Definition.Other`. The Rust crate drops it.
- A monitor's unknown members are in `additional`, not `additional_properties`, and `type` is `kind`.
- `Client.Live` checks the site, the keys and the rate limit when it is provided.

## Limits found in Blood 0.0.19

The port was written with 0.0.19 and now uses 0.0.22. Unless it says so, a point was not checked again.

- `http` had no layer that decompresses answers, so `transport.blood` decodes gzip itself, in steps, under
  `max_response_bytes`. Blood 0.0.22 has `http.Client.Decompress`; the port doesn't use it yet.
- Only the program's own package may provide `std.sys.Host`, so a library with a `main` can't be used as a dependency.
  That is why `examples` is a package of its own.
- The HTTP transport has no TCP keepalive setting.
