# Phase 2 · Core engine test record

**13 December 2026 · 0.2.0a1 · Linux loopback**

[Run the engine](SETUP.md) · [Test sources](../tests) · [Original test plan](VERIFICATION.md) · [Roadmap](ROADMAP.md)

## Local result

The installed wheel passed **32 of 32 tests in three consecutive runs**. No cases were skipped. The runs took 6.128 s, 6.161 s and 6.276 s. The package was built with setuptools using an offline wheel build, then installed into a separate target directory. The test process imported the installed engine. AsyncSSH and websockets were loaded from verified GitHub tag sources outside the checkout. This checks the engine and its installed entry point. It does not prove a fresh online dependency resolution.

| Component | Local version or condition |
|---|---|
| Host | Debian 13 x86-64, Python 3.12.16, Python TLS provider OpenSSL 3.5.9 |
| Independent programs | OpenSSH server 10.0p2, curl 8.14.1 |
| Python packages | h11 0.16.0, AsyncSSH 2.24.2, websockets 17.4, cryptography 50.0.0 |
| Credentials | Temporary local CA, leaf certificates and Ed25519 keys generated for the tests |
| Network | Owned loopback fixtures, IPv4 and IPv6. No public proxy, cellular plan or external SSH account was used. |

## Tests mapped to the plan

A passing check refers only to the behavior in the middle column. Remaining coverage is explicit.

| Case | Verified locally | Remaining coverage |
|---|---|---|
| P1 · TCP | Concurrent listeners, large byte-for-byte echo, IPv6, half-close, lock, port reuse, failed startup rollback, forced drain | Slow mobile path and long soak |
| P2 · HTTP | curl interoperability, absolute-form GET, streamed chunked POST, hop-header and credential stripping, conflicting authority and lengths | More origin behaviors and early response handling |
| P3 · CONNECT | Opaque TLS through an HTTP proxy, queued bytes after the handshake, authentication, policy and refused upstream | Live application interoperability |
| P4 · HTTPS proxy | Verified TLS to the proxy with a second verified client TLS connection through CONNECT | Independent browser and Windows trust-store tests |
| P5 · SOCKS4 | Split request, IPv4 CONNECT and rejected BIND | Additional legacy clients |
| P6 · SOCKS5 | Username/password, denied methods and targets, domain, IPv4, IPv6, curl | More client stacks and mixed network topologies |
| P7 · UDP | Fixed datagram echo and cleanup | Mapping exhaustion, loss, expiry under load and wider address-family coverage |
| P8 · SOCKS5 UDP | UDP ASSOCIATE, reply framing, unexpected source and fragment rejection, TCP teardown, disabled mode, rejected UDP-over-SSH configuration | NAT and radio transition behavior |
| P9 · TLS | Verified TLS 1.2 and 1.3, wrong identity, expired certificate and untrusted CA | Certificate rotation during load |
| P10 · SSH | Independent OpenSSH server, two concurrent channels on one connection, independent close, channel quota and wrong key | Recovery and permission changes during traffic |
| P11 · SSH over TLS | Mutual TLS, two SSH channels, missing gateway client certificate and wrong SSH key rejection | External controlled gateway and interruption tests |
| P12 · WS and WSS | End-to-end SSH over both transports, binary fragmentation, ping, text and oversize rejection, fixed path, wrong outer and inner identities | Extended slow-consumer tests and real network drop testing |
| O1 · Admission | Destination checks, private DNS answers, mapped addresses, self-route protection, client and handshake caps, timeout and aggregate rate cap | Broader security review, platform and service-level protections |

The CLI was also checked against [local.toml](../examples/local.toml) and [proxy.toml](../examples/proxy.toml) with an ephemeral password. A manual local probe established the configured TCP connection. The CLI integration test exercises a separate process, check while running, real byte transfer and SIGTERM.

### Additional smoke load

A separate local harness started and stopped the installed engine three times. Each round ran 64 concurrent TCP echo clients sending 65,536 random bytes each. The harness compared each response with its input. All 192 transfers succeeded. The counters recorded 12,582,912 bytes in each direction, zero rejected sessions and zero errors. After every stop, the harness returned to eight open descriptors and one asyncio task, the measured fixture baseline. This short run cannot establish long-term memory stability or carrier performance.

## Reproduce the suite

Use an isolated Linux environment with curl and the OpenSSH server executable on PATH. The fixture starts its own loopback-only SSH process with temporary keys and a restricted destination. It leaves the system SSH configuration untouched.

~~~sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install '.[all]'
python -W always::ResourceWarning -m unittest discover -v
~~~

A missing sshd or curl can cause skips. A skipped test does not qualify as a pass. The CI definition targets Ubuntu with Python 3.11, 3.12 and 3.13. Local results above cover only Python 3.12.16.

## Current boundaries

- This is an alpha for controlled testing. No stable release, production certification, external security scan or unsupported-platform claim is made.
- A new request may reopen a closed SSH connection. Background route monitoring, retry budgets, fallback, watchdogs and network recovery belong to Phase 3. Interrupted transactions are never replayed by the engine.
- The Loop product, authorized plan, eSIM profile operations, physical SIM, 3G, 4G, 5G, Windows and a remote VPS remain unverified. The dashboard, installer, systemd and Docker packaging belong to Phase 4.
- The complete Phase 5 audit, dependency lock review, distribution licensing and long soak remain outstanding.
