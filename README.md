# datadog (Blood)

[![CI](https://github.com/jimmystridh/datadog-api-blood/actions/workflows/ci.yml/badge.svg)](https://github.com/jimmystridh/datadog-api-blood/actions/workflows/ci.yml)

A port of the Rust crate [datadog-api](https://github.com/jimmystridh/datadog-mcp/tree/main/datadog-api) to
[Blood](https://github.com/anomalyco/blood) 0.0.30: a typed client for the Datadog API, with retries, rate limiting,
conditional requests, and all nine Datadog sites.

```sh
export PATH="$HOME/.blood/bin:$PATH"
blood pkg fetch
blood test
blood check && blood lint
```

The tests run against a stubbed transport and a controlled clock. They need no keys and make no requests.

> Blood is pre-alpha, and its TLS and cryptography are unaudited. Don't send production keys through this client yet.

## Example

```blood
namespace app

pub fn main() -> u8 {
    provide { std.sys.Host, std.tasks.PoolTasks, http.DnsLookup, tls.Unaudited, std.Log.Null } {
        try {
            let config = datadog.Config.from_env()?
            provide { http.Client.Reactor(config.reactor_config()), datadog.Client.Live(config) } {
                for monitor in datadog.monitors.list()? {
                    std.sys.Stdio.write_out("${monitor.id ?? 0}: ${monitor.name ?? ""}\n") ?? ()
                }
            }
            0
        } catch {
            error => {
                std.sys.Stdio.eprintln("$error")
                1
            }
        }
    }
}
```

`examples/` has four programs: `basic_usage`, `custom_config`, `error_handling` and `standalone_api`. Run one with
`blood run examples.basic_usage.main`.

## Install

Use Blood 0.0.30 and Clang 18 or newer (Apple Clang 17 on a Mac). Add the package to your app's `package.blood`, with `http`, which sends the requests:

```blood
Package {
    name: "app"
    entry: "app.main"
    toolchain: "0.0.30"
    deps: [
        Dep { name: "datadog", source: .Git { url: "https://github.com/jimmystridh/datadog-api-blood.git", branch: "main" }, caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler] }
        Dep { name: "tls", source: .Blood, caps: [.Fs] }
        Dep { name: "http", source: .Blood, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
    ]
    grants: [
        Grant { source: .Blood, via: ["http", "schedule"], caps: [.Clock] }
        Grant { source: .Blood, via: ["http", "tls.io"], caps: [.Fs, .Net] }
    ]
}
```

Then run `blood pkg lock`. It records the chosen commit in `package.lock`: commit that file with your app, and use
`blood pkg update datadog` to pick up changes. In a workspace, `grants` belong in `workspace.blood`.

## Configuration

`Config.from_env` reads `DD_API_KEY`, `DD_APP_KEY` and `DD_SITE`. `Config.from_env_or_file` tries these in order:

1. the environment
2. the system's credential store, when a `datadog.Keyring` layer is provided (`Keyring.MacOs` on macOS)
3. `~/.datadog-mcp/credentials.json`, which only its owner may be able to read

`Config.new(api_key, app_key).with_site("datadoghq.eu")` sets it in code. The site is `datadoghq.com` unless you say
otherwise. The fields `retry`, `http` and `rate_limit` hold the policies.

The keys are `std.Redacted` values. They are left out of the text of a `Config`, and they are replaced in error messages
and log lines, also when Datadog's answer repeats them.

## API modules

Each module is a namespace of functions that need `datadog.Client`.

| Area | Modules |
|---|---|
| Monitoring | `monitors` `alerting` `dashboards` `widgets` `slos` `downtimes` `synthetics` `notebooks` |
| Telemetry | `metrics` `metrics_config` `logs` `logs_config` `events` `apm` `traces` `rum` `error_tracking` `database_monitoring` `analytics` |
| Infrastructure | `infrastructure` `network` `observability_pipelines` `platform` |
| Security and response | `security` `incidents` `cases` `workflows` |
| Delivery | `software_delivery` `feature_flags` `experiments` |
| Organization | `teams` `users` `slack` `reference_tables` |

For an endpoint without a function, use `datadog.Client.get`, `post`, `put`, `patch` and `delete`. `post_search` is for
a POST that only reads, which is safe to retry.

## Differences from the Rust crate

- The client is a service. There are no `MonitorsApi::new(client)` objects, and names don't repeat their module:
  `MonitorsApi::list_monitors` is `datadog.monitors.list`.
- The HTTP transport, the clock, the log and the credential store are layers that the program provides.
- The keyring works on macOS only, and only for reading.
- `http.tcp_keepalive_secs` is read and kept, but has no effect.
- [UPSTREAM.md](UPSTREAM.md) lists the remaining differences, and what is kept although it looks odd.

## License

MIT
