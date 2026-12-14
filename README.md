# Esim Loop End

A Python asyncio proxy and tunneling engine for authorized IP connections. It can run on a host connected through an eSIM, a physical SIM, Wi-Fi or Ethernet.

**Phase 5 · [Download v0.5.0rc1](https://github.com/drabkb786/Esim-loop-end/releases/tag/v0.5.0rc1) · Release candidate**

Monitor routes, manage connections and apply configuration changes from a local web console. Linux hosts can optionally read a ModemManager device. Profile operations are separate local commands. Live Loop eSIM service, carrier handover, full Windows support and production readiness remain unverified.

[Phase 5 verification](docs/PHASE-5.md) · [Release notes](CHANGELOG.md) · [Dashboard](docs/CONSOLE.md) · [Deployment](docs/DEPLOYMENT.md) · [Phase 4 tests](docs/PHASE-4.md) · [Setup](docs/SETUP.md) · [Recovery guide](docs/RECOVERY.md) · [Recovery trials](docs/PHASE-3.md) · [Core tests](docs/PHASE-2.md) · [Roadmap](docs/ROADMAP.md) · [Source](src/esim_loop_end)

## Start a local forward

Use Python 3.11–3.13 for the tested Linux versions. From the repository root on Linux, create an isolated environment and install the core package.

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

## Open the console

Stop the previous forward before starting this process. In an activated environment, use a private working copy of the example and enter a random operator key of 24–256 printable ASCII characters from a password manager.

~~~sh
python -m pip install --only-binary=:all: --require-hashes -r requirements.txt
python -m pip install --no-deps '.[all]'
python -m pip check
umask 077
mkdir -p local
test -e local/config.toml || cp examples/local.toml local/config.toml
read -rs -p 'Operator key ' ESIM_OPERATOR_KEY
printf '\n'
export ESIM_OPERATOR_KEY
esim-loop-end panel local/config.toml
~~~

Visit **http://127.0.0.1:8790/** on the same computer. Sign in with the operator key. Use a separate viewer key for read-only access. The console reports observed payload traffic and health measurements. A configured listener alone cannot prove a usable mobile connection.

- [Console and devices](docs/CONSOLE.md) covers permissions, session controls, local backups, optional modem diagnostics and eUICC safeguards.
- [Deployment and rollback](docs/DEPLOYMENT.md) covers Docker, systemd, Ubuntu or Debian hosts, Windows user mode and local access from a workstation.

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
python -m pip install --only-binary=:all: --require-hashes -r requirements.txt
python -m pip install --no-deps '.[all]'
python -m pip check
python -m unittest discover -v
~~~

For a verified wheel, follow the [release installation and rollback guide](docs/DEPLOYMENT.md). The full runtime lock targets supported Linux and Windows wheels. Other platforms may need a separately reviewed lock.

The complete suite also needs curl and the OpenSSH server executable on PATH. Tests create ephemeral keys and isolated listeners. Read [the evidence and limitations](docs/PHASE-2.md) before treating any mode as supported in a new environment.

See the [recovery test record](docs/PHASE-3.md) for measured timings and limitations. See the [console and deployment report](docs/PHASE-4.md) for device simulations, CI coverage, performance and remaining work before a stable release.

## Project documents

- [Detailed delivery plan](docs/ROADMAP.md)
- [Phase 1 comparison of eight requested projects](docs/PHASE-1.md)
- [Dependency and license research](docs/DEPENDENCIES.md)
- [Third-party dependency register](THIRD_PARTY_NOTICES.md)
- [Original architecture and recovery design](docs/ARCHITECTURE.md)
- [Protocol, mobile and fault test plan](docs/VERIFICATION.md)
- [Pinned research inventory](docs/research/sources.json)

No reference implementation is vendored. Copyright © 2026 drabkb786. All rights reserved. See [LICENSE](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md).
