# Esim Loop End

A Python asyncio proxy and tunneling engine for authorized IP connections. It can run on a host connected through an eSIM, a physical SIM, Wi-Fi or Ethernet.

**Phase 3 · 0.3.0a1 · Development build**

The engine now monitors selected upstreams, reconnects interrupted tunnels and switches to explicitly authorized backups. Linux loopback tests cover forwarding and fault recovery. Live Loop eSIM service, carrier handover, full Windows support and production readiness remain unverified.

[Setup guide](docs/SETUP.md) · [Recovery guide](docs/RECOVERY.md) · [Recovery trials](docs/PHASE-3.md) · [Core tests](docs/PHASE-2.md) · [Roadmap](docs/ROADMAP.md) · [Source](src/esim_loop_end)

## Start a local forward

Use Python 3.11 or later. From the repository root on Linux, create an isolated environment and install the core package.

~~~sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
esim-loop-end check examples/local.toml
esim-loop-end run examples/local.toml
~~~

The [local configuration](examples/local.toml) forwards two loopback ports, 18080 and 18081, to an existing service at 127.0.0.1 on port 18000. To test with a new empty directory, run the following in a second terminal.

~~~sh
python3 -m http.server 18000 --bind 127.0.0.1 --directory "$(mktemp -d)"
~~~

From a third terminal, verify that both listeners reach the local origin.

~~~sh
curl --noproxy '*' http://127.0.0.1:18080/
curl --noproxy '*' http://127.0.0.1:18081/
~~~

Stop both processes with Ctrl+C. The [setup guide](docs/SETUP.md) covers authenticated proxy access, certificate files, SSH trust, wrapped gateways, connection limits and diagnostics.

## Automatic recovery

Set `recover = true` on a supported listener to enable independent health checks. Existing configurations keep their on-demand behavior. A separate optional watchdog restarts failed workers.

~~~sh
esim-loop-end check examples/recovery.toml
esim-loop-end watch examples/recovery.toml
~~~

Stop the previous example before starting this one. The [recovery example](examples/recovery.toml) expects local HTTP services on ports 18000 and 18001. See [how to test failover](docs/RECOVERY.md). A broken stream requires a fresh request from the client. The engine never replays its contents.

## Implemented modes

| Mode | Current scope |
|---|---|
| TCP and UDP | Fixed targets, explicit IPv4 or IPv6 listeners, connected per-client UDP sockets |
| HTTP and HTTPS proxy | Basic authentication, absolute-form HTTP/1.1, CONNECT and optional client-to-proxy TLS |
| SOCKS4 and SOCKS5 | SOCKS4 IPv4 CONNECT, SOCKS5 authenticated CONNECT and optional direct UDP ASSOCIATE |
| TLS | Verified outbound TLS 1.2 and 1.3 for a fixed target and approved backups |
| SSH | Public-key authentication, route-specific host-key verification, shared connections and bounded channels |
| SSH over TLS, WS or WSS | Fixed-target gateways, mutual TLS for remote wrappers and binary WebSocket framing. Plain WS is loopback-only. |

Local proxy and forwarding listeners require loopback binds. Remote gateway binds require a specific IP, source ranges, client certificates and a fixed loopback backend. SSH routes never fall back to direct egress. Use only authorized accounts, devices, subscriptions and destinations.

## Development and verification

~~~sh
python -m pip install '.[all]'
python -m unittest discover -v
~~~

The complete suite also needs curl and the OpenSSH server executable on PATH. Tests create ephemeral keys and isolated listeners. Read [the evidence and limitations](docs/PHASE-2.md) before treating any mode as supported in a new environment.

See the [recovery test record](docs/PHASE-3.md) for measured timings and limitations. Phase 4 covers the web dashboard, cellular diagnostics, supported device interfaces and deployment.

## Project documents

- [Detailed delivery plan](docs/ROADMAP.md)
- [Phase 1 comparison of eight requested projects](docs/PHASE-1.md)
- [Dependency and license research](docs/DEPENDENCIES.md)
- [Third-party dependency register](THIRD_PARTY_NOTICES.md)
- [Original architecture and recovery design](docs/ARCHITECTURE.md)
- [Protocol, mobile and fault test plan](docs/VERIFICATION.md)
- [Pinned research inventory](docs/research/sources.json)

No reference implementation is vendored. Project licensing remains an owner decision.
