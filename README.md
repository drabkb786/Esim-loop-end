<p align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="./docs/assets/cover-mobile.svg">
    <img src="./docs/assets/cover.svg" width="100%" alt="Esim Loop End · Python asyncio proxy and tunnel recovery for SSH, TLS, HTTP and SOCKS">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/drabkb786/Esim-loop-end/releases/tag/v0.5.0rc1"><img src="./docs/assets/download.svg" alt="Download v0.5.0rc1 · Pre-release" width="306"></a>
</p>

<p align="center">
  <a href="#quick-start"><strong>Quick start</strong></a> &nbsp; · &nbsp;
  <a href="#protocols">Protocols</a> &nbsp; · &nbsp;
  <a href="docs/CONSOLE.md">Dashboard</a> &nbsp; · &nbsp;
  <a href="docs/DEPLOYMENT.md">Deploy</a> &nbsp; · &nbsp;
  <a href="docs/PHASE-5.md">Test results</a>
</p>

**Esim Loop End** routes local applications through a Python proxy or a fixed tunnel. It works over an existing, authorized IP connection. Configure a backup route, monitor its health and manage connected clients from a local web console.

> [!IMPORTANT]
> **Release candidate** · Tests cover isolated networks and simulated interruptions. Live Loop eSIM, physical SIM handovers and an eight-hour workload still need verification. Windows coverage is limited. [Read the release notes](CHANGELOG.md).

## Quick start

### 1. Start the local forward

On Linux, use Python 3.11–3.13. From the repository root, create an isolated environment and install the core package.

~~~sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
esim-loop-end check examples/local.toml
esim-loop-end run examples/local.toml
~~~

### 2. Start a test service

The [local configuration](examples/local.toml) forwards two loopback ports, 18080 and 18081, to an existing service at 127.0.0.1 on port 18000. To test with a new empty directory, run the following in a second terminal.

~~~sh
python3 -m http.server 18000 --bind 127.0.0.1 --directory "$(mktemp -d)"
~~~

### 3. Verify both ports

From a third terminal, verify that both listeners reach the local origin.

~~~sh
curl --noproxy '*' http://127.0.0.1:18080/
curl --noproxy '*' http://127.0.0.1:18081/
~~~

Stop both processes with Ctrl+C. The [setup guide](docs/SETUP.md) covers authenticated proxy access, certificate files, SSH trust, wrapped gateways, connection limits and diagnostics.

## Protocols

| Mode | Current scope |
|---|---|
| TCP and UDP | Fixed targets, explicit IPv4 or IPv6 listeners, connected per-client UDP sockets |
| HTTP and HTTPS proxy | Basic authentication, absolute-form HTTP/1.1, CONNECT and optional client-to-proxy TLS |
| SOCKS4 and SOCKS5 | SOCKS4 IPv4 CONNECT, SOCKS5 authenticated CONNECT and optional direct UDP ASSOCIATE |
| TLS | Verified outbound TLS 1.2 and 1.3 for a fixed target and approved backups |
| SSH | Public-key authentication, route-specific host-key verification, shared connections and bounded channels |
| SSH over TLS, WS or WSS | Fixed-target gateways, mutual TLS for remote wrappers and binary WebSocket framing. Plain WS is loopback-only. |

Local proxy and forwarding listeners require loopback binds. Remote gateway binds require a specific IP, source ranges, client certificates and a fixed loopback backend. SSH routes never fall back to direct egress. Use only authorized accounts, devices, subscriptions and destinations.

### Configuration examples

| Task | Configuration |
|---|---|
| Forward to a local service | [Local TCP](examples/local.toml) |
| Set up a proxy | [Proxy listeners](examples/proxy.toml) |
| Connect through SSH | [SSH](examples/ssh.toml) · [Secure WebSocket](examples/wss.toml) |
| Configure a gateway | [Gateway](examples/gateway.toml) |
| Test backup routes | [Recovery](examples/recovery.toml) |

## Automatic recovery

Set `recover = true` on a supported listener to enable independent health checks. Existing configurations keep their on-demand behavior. A separate optional watchdog restarts failed workers.

~~~sh
esim-loop-end check examples/recovery.toml
esim-loop-end watch examples/recovery.toml
~~~

Stop the previous example before starting this one. The [recovery example](examples/recovery.toml) expects local HTTP services on ports 18000 and 18001. See [how to test failover](docs/RECOVERY.md). A broken stream requires a fresh request from the client. The engine never replays its contents.

## Local dashboard

Stop any running example before opening the dashboard. In an activated environment, use a private working copy of the example and enter a random operator key of 24–256 printable ASCII characters from a password manager.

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

Visit **http://127.0.0.1:8790/** on the same computer. Sign in with the operator key. Use a separate viewer key for read-only access. The console reports observed payload traffic and health measurements. On Linux it can also read modem diagnostics through ModemManager. Profile changes use separate local commands. A configured listener alone cannot prove a usable mobile connection.

- [Console and devices](docs/CONSOLE.md) covers permissions, session controls, local backups, optional modem diagnostics and eUICC safeguards.
- [Deployment and rollback](docs/DEPLOYMENT.md) covers Docker, systemd, Ubuntu or Debian hosts, Windows user mode and local access from a workstation.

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

<details>
<summary><strong>Architecture, research and project documents</strong></summary>

- [Source code](src/esim_loop_end)
- [Release verification](docs/PHASE-5.md)
- [Detailed delivery plan](docs/ROADMAP.md)
- [Phase 1 comparison of eight requested projects](docs/PHASE-1.md)
- [Dependency and license research](docs/DEPENDENCIES.md)
- [Third-party dependency register](THIRD_PARTY_NOTICES.md)
- [Original architecture and recovery design](docs/ARCHITECTURE.md)
- [Protocol, mobile and fault test plan](docs/VERIFICATION.md)
- [Pinned research inventory](docs/research/sources.json)

No reference implementation is vendored.

</details>

---

Copyright © 2026 [drabkb786](https://github.com/drabkb786). All rights reserved. [License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
