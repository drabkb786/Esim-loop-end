# Esim Loop End

A Python asyncio proxy and tunneling engine for authorized IP connections. It can run on a host connected through an eSIM, a physical SIM, Wi-Fi or Ethernet.

**Phase 2 · 0.2.0a1 · Development build**  
The engine and protocol handlers are implemented. Local Linux integration tests cover direct and SSH forwarding, TLS, HTTP, SOCKS and WebSockets. Real Loop eSIM service, carrier handover, Windows compatibility and production readiness remain unverified.

[Setup guide](docs/SETUP.md) · [Test results](docs/PHASE-2.md) · [Roadmap](docs/ROADMAP.md) · [Source](src/esim_loop_end)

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

## Implemented modes

| Mode | Current scope |
|---|---|
| TCP and UDP | Fixed targets, explicit IPv4 or IPv6 listeners, connected per-client UDP sockets |
| HTTP and HTTPS proxy | Basic authentication, absolute-form HTTP/1.1, CONNECT and optional client-to-proxy TLS |
| SOCKS4 and SOCKS5 | SOCKS4 IPv4 CONNECT, SOCKS5 authenticated CONNECT and optional direct UDP ASSOCIATE |
| TLS | Verified outbound TLS 1.2 and 1.3 for one fixed target |
| SSH | Public-key authentication, route-specific host-key verification, shared connections and bounded channels |
| SSH over TLS, WS or WSS | Fixed-target gateways, mutual TLS for remote wrappers and binary WebSocket framing. Plain WS is loopback-only. |

Local proxy and forwarding listeners require loopback binds. Remote gateway binds require a specific IP, source ranges, client certificates and a fixed loopback backend. SSH routes never fall back to direct egress. Use only authorized accounts, devices, subscriptions and destinations.

## Development and verification

~~~sh
python -m pip install '.[all]'
python -m unittest discover -v
~~~

The complete suite also needs curl and the OpenSSH server executable on PATH. Tests create ephemeral keys and isolated listeners. Read [the evidence and limitations](docs/PHASE-2.md) before treating any mode as supported in a new environment.

Automatic route recovery, failover and service supervision are scheduled for Phase 3. The web dashboard, cellular diagnostics and profile management are scheduled for Phase 4. A failed stream closes without replaying its data.

## Project documents

- [Detailed delivery plan](docs/ROADMAP.md)
- [Phase 1 comparison of eight requested projects](docs/PHASE-1.md)
- [Dependency and license research](docs/DEPENDENCIES.md)
- [Third-party dependency register](THIRD_PARTY_NOTICES.md)
- [Architecture and planned recovery states](docs/ARCHITECTURE.md)
- [Protocol, mobile and fault test plan](docs/VERIFICATION.md)
- [Pinned research inventory](docs/research/sources.json)

No reference implementation is vendored. Project licensing remains an owner decision.
