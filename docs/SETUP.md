# Setup and operation

[Overview](../README.md) · [Examples](../examples) · [Core tests](PHASE-2.md) · [Automatic recovery](RECOVERY.md) · [Recovery trials](PHASE-3.md)

The commands below assume an activated virtual environment in a checkout. Use a private, writable directory for your active configuration. Paths to credentials are relative to the TOML file. Keep local configurations and all private material out of Git.

## Installation and lifecycle

| Install command | Capabilities |
|---|---|
| `python -m pip install .` | TCP, TLS, UDP, HTTP, HTTPS proxy and SOCKS |
| `python -m pip install '.[ssh]'` | Also native SSH and SSH over TLS |
| `python -m pip install '.[ws]'` | Also WebSocket gateway roles |
| `python -m pip install '.[panel]'` | Adds the [local console](CONSOLE.md) to direct forwarding |
| `python -m pip install '.[all]'` | All transports, including SSH over WS or WSS, and the full Python test dependencies |

These commands install from a development checkout. For a pinned evaluation install, use the [verified release bundle](DEPLOYMENT.md). The CLI is also available as `python -m esim_loop_end`. Each process uses one TOML file. A small OS-locked file beside it prevents two owners. Its presence after shutdown is normal. The kernel releases ownership on exit.

~~~sh
esim-loop-end check examples/local.toml
esim-loop-end probe examples/local.toml --listener local-forward
esim-loop-end run examples/local.toml
~~~

- `check` validates structure, addresses, credentials, enabled extras and policy without opening a listener or contacting an upstream. It cannot verify port availability, remote identities or reachability.
- `probe` opens and closes the configured upstream connection. It uses the same target policy, TLS checks and SSH route as a real session. It checks the primary specified by the file. Timing includes the selected health check. The default is connection setup only. Radio latency requires independent measurement.
- `run` starts every listener or rolls back the startup. On SIGTERM or Ctrl+C on Linux, the engine stops accepting work, gives active sessions time to finish and closes the rest. To change settings, stop, validate the replacement and start it. Keep the previous configuration for rollback.
- `watch` runs the engine under a local process watchdog with bounded restarts. Use either this command or an external supervisor for the worker. See the [recovery guide](RECOVERY.md) for the distinction between listener startup and service readiness.

Use [the console guide](CONSOLE.md) for `panel`, `profiles`, offline `backup` and `restore`. The [deployment guide](DEPLOYMENT.md) covers systemd, Docker and Windows.

## Authenticated HTTP and SOCKS

The [proxy example](../examples/proxy.toml) only permits a service at `127.0.0.1:18000`. Set the password in the process environment using a private prompt in Bash. Choose 16–255 UTF-8 bytes. Use unique credentials.

~~~sh
read -rs -p 'Local proxy password ' ESIM_PROXY_PASSWORD
printf '\n'
export ESIM_PROXY_PASSWORD
esim-loop-end check examples/proxy.toml
esim-loop-end run examples/proxy.toml
unset ESIM_PROXY_PASSWORD
~~~

Configure the client for user `local` with the same password, HTTP on `127.0.0.1:18082` or SOCKS5 on `127.0.0.1:11080`. Clients often bypass localhost by default. For this test, use a client that can explicitly proxy the loopback destination. Avoid storing credentials in URLs, logs or shell history.

HTTP forwarding accepts one HTTP/1.1 request per connection. CONNECT preserves an opaque stream after the upstream opens. An `https` listener adds a server `cert` and `key` to protect the proxy leg. Origin TLS trust remains with the client. SOCKS4 has no secure password exchange. Avoid it on shared machines. SOCKS5 UDP requires `udp = true`, a direct listener and an explicit destination in `allow`. It closes with its TCP control socket. The defaults provide no general-purpose DNS or Internet relay.

## Listener reference

Each `[[listeners]]` entry needs a unique `name`, a `mode` and a literal `bind` in `IP:port` or `[IPv6]:port` form. Wildcard binds, port zero and duplicate endpoints are rejected. Prefer addresses on `127.0.0.1` or `::1`. Local source access defaults to the bind address. Fixed local TCP/UDP and SOCKS4 rely on host-local trust.

| Mode | Required additional fields | Optional fields |
|---|---|---|
| `tcp` | `target` | `route`, `health_target` |
| `tls` | `target` | `ca`, client `cert` and `key`, `health_target` |
| `udp` | `target` | None |
| `http`, `socks5` | `allow`, `user`, `password_env` | `route`, `health_target`, direct SOCKS5 also accepts `udp` |
| `https` | Same as HTTP plus `cert` and `key` | `route`, `health_target` |
| `socks4` | `allow` | `route`, `health_target` |
| `tls_gateway` and `wss_gateway` | Fixed loopback `target`, `ca` for clients, server `cert` and `key` | `sources` is mandatory for remote binds |
| `ws_gateway` | Fixed loopback `target` | Loopback only, `sources` |

Use exact `host:port` strings. Domain names are ASCII or IDNA A-labels. Hostnames are resolved locally, including for SSH channels. The engine checks each answer before passing a numeric address to the transport. A private or loopback DNS result also needs a separate matching IP and port entry. Fixed-target configurations should use an explicit IP for private networks. Prohibited destinations include link-local, unspecified, multicast and this configuration's listener endpoints. Keep admin services and infrastructure endpoints outside the allowlist. A health target must already be authorized. Fixed TCP and TLS listeners can enable `recover`, `health_check` and direct `backup_targets`. SSH-backed TCP, HTTP, HTTPS, SOCKS4 and SOCKS5 listeners use `backup_routes`. See [recovery options](RECOVERY.md) for conditions and defaults.

## SSH and gateway trust

1. Prepare a dedicated, forwarding-only account on a server you administer. Restrict the allowed TCP destinations at that server. Keep shell, agent and unrelated forwarding privileges disabled. The client manages no system SSH configuration.
2. Place an unencrypted, dedicated SSH private key in a protected file accessible only to the process account. The current client has no passphrase prompt or agent integration. On POSIX, use mode `0600` or stricter for private keys.
3. Obtain the SSH host public key independently from the server administrator. In a dedicated `known_hosts` file, use the configured alias as the first field, followed by the verified key type and public key. For the examples the alias is `lab-ssh`. Keep this file writable only by the operator. Do not trust an unverified first connection.
4. Copy [ssh.toml](../examples/ssh.toml) into the private configuration directory. Set `server`, `user`, `identity`, `known_hosts`, `alias` and the authorized target. Targets behind a route are dialed by the SSH server, so loopback there refers to the server. Each route has a channel limit and one SSH identity. Use a distinct route for each trust boundary.
5. Validate and run the client. By default the first request opens the SSH session. A failed route fails the request. With `recover = true`, a shared supervisor establishes the session and checks an approved destination before admitting new traffic.

For wrapped SSH, use [gateway.toml](../examples/gateway.toml) on the controlled gateway and [wss.toml](../examples/wss.toml) on the client. The included addresses are for a local lab. Use your own certificate files and a dedicated client CA. The certificate SAN must match the exact gateway host or IP, and the client certificate must be valid for client authentication. The inner SSH host key is verified independently of this TLS link.

| Route mode | Gateway mode | Transport |
|---|---|---|
| `ssh` | Existing authorized SSH service | Native SSH |
| `ssh_tls` | `tls_gateway` | Mutual TLS, then SSH |
| `ssh_wss` | `wss_gateway` | Mutual TLS, RFC 6455 binary messages at `/ssh`, then SSH |
| `ssh_ws` | `ws_gateway` | Loopback-only protocol tests, no TLS fields |

The wrapped client uses an ephemeral loopback TCP pair to adapt the outer stream to AsyncSSH. The pair checks its peer and accepts a single connection. For a remote gateway, use a specific interface, narrow source CIDRs and an external firewall. Application admission limits apply after the outer TLS or WebSocket handshake. They do not replace network-level connection limits. Use separate gateway and client configuration files.

## Resource settings and diagnostics

`revision` is a positive configuration revision. The [local example](../examples/local.toml) lists the exact defaults for `[limits]`. Time values are in seconds. The client and setup limits are process-wide. `attempts_per_minute` is a sliding aggregate budget for incoming sessions and newly admitted fixed UDP flows. `udp_mappings` bounds simultaneous mappings. `udp_idle` expires each mapping independently. An idle SOCKS5 UDP control session closes when its periodic idle check finds no live mappings. Open a fresh association to resume. `drain_timeout` bounds the remaining relay direction after EOF and the graceful shutdown window. The engine records accepted, rejected, failed and directional payload counters per listener in `Engine.stats`. The `drain_expired` counter tracks sessions whose remaining relay direction exceeded the drain window after EOF. This can happen after a successful exchange because TLS cannot forward a TCP half-close. It can also cut short a slow response. Investigate repeated expirations and set the window above the longest response delay you intend to allow.

| Observation | Check |
|---|---|
| Configuration rejected | Look for unknown fields, duplicate binds, missing environment values, inaccessible private files or missing package extras. |
| HTTP 407 or SOCKS authentication rejection | Check the username, local environment reference and client method. |
| HTTP 403 or SOCKS policy rejection | Confirm the exact target and every DNS answer are permitted. |
| TLS or SSH connection fails | Check clock, certificate chain, SAN, dedicated client CA, SSH alias and authorized public key independently. Keep verification enabled. |
| Forward closes unexpectedly | Inspect upstream availability, idle and setup deadlines, channel limits and the allowlist. A new request is necessary after an interrupted stream. |

For device support and production validation requirements, see the [verification plan](VERIFICATION.md).
