# Proposed architecture

[Overview](../README.md) · [Source review](PHASE-1.md) · [Roadmap](ROADMAP.md) · [Verification](VERIFICATION.md)

This is the original design. The [setup guide](SETUP.md) describes implemented modes and actual defaults. The [recovery guide](RECOVERY.md) documents the implemented state machine, retry accounting and operational limits. The initial target is a Python 3.11+ process on an authorized host. A separate, optional gateway on an operator-controlled VPS terminates wrapped SSH transports. Native SSH requires only an authorized SSH service. A VPS alone cannot manage a SIM inside a remote phone.

## Deployment boundaries

| Role | Owns | Must never receive |
|---|---|---|
| Client engine on the data-connected host | Local listeners, authentication, policy, route selection, SSH channels, counters and reconnection | SIM activation codes or unrestricted device control |
| Optional gateway on a VPS | Authenticated TLS or WSS entry, resource limits and one fixed local SSH destination | Arbitrary forwarding targets supplied in a WebSocket URL or header |
| Cellular adapter on the device host | Read-only network events, modem capabilities and explicitly authorized local profile operations | General proxy credentials or unrestricted dashboard commands |
| Management service | Local authenticated control, sanitized snapshots, event history and configuration revisions | Private keys, raw credentials, traffic contents or unredacted modem identifiers |

## Client request path

1. A listener has a fixed protocol, bind address, authentication policy, destination policy, limits and route group. Bind to loopback by default. Refuse ambiguous wildcard and IPv4/IPv6 dual-bind overlaps at startup.
2. Reserve a client slot and apply source rate limits before expensive work. Parse a bounded handshake, authenticate the principal and authorize the requested host and port. Authenticate each new client independently.
3. Normalize IP literals, including mapped IPv6 addresses. Check domain rules before lookup. Resolve through the permitted path, validate addresses against policy, then connect to a vetted address. Preserve the verified hostname for TLS. Avoid a second unchecked lookup. Enforce equivalent controls at the final egress if resolution is remote.
4. The route manager returns a ready, policy-compatible route or an explicit error. Direct egress requires explicit configuration. Open the outbound channel before reporting CONNECT or SOCKS success.
5. Relay in both directions with flow control. Preserve any valid trailing bytes after the handshake. On EOF, half-close where supported and bound the drain of the other direction. On cancellation or failure, cancel sibling work, close resources and release the slot exactly once.
6. Record counts, duration and a sanitized reason. Keep payloads, authorization headers, query strings and secrets out of events.

## Protocol contracts

| Mode | Planned behavior | Boundary |
|---|---|---|
| HTTP/1.1 | Use h11 for request and response framing. Validate absolute-form authority, rebuild origin-form requests, strip proxy credentials and hop-by-hop fields, stream bodies and check every request. | Reject ambiguous lengths, conflicting authorities and unsupported upgrades. First milestone can close after one request. |
| CONNECT and HTTPS proxy | CONNECT establishes an opaque TCP tunnel. A TLS-protected proxy listener additionally authenticates and encrypts the client-to-proxy leg. | No interception or substitute certificates for destination HTTPS. Test the two modes independently under [RFC 9110 `9.3.6](https://www.rfc-editor.org/rfc/rfc9110#section-9.3.6). |
| SOCKS4 | IPv4 CONNECT on a restricted loopback listener, off by default. | USERID is not a secure credential. Reject BIND and unsupported address forms. Treat SOCKS4a as a separate extension. |
| SOCKS5 | CONNECT for IPv4, IPv6 and domains. Negotiate authenticated methods. Support UDP ASSOCIATE only on permitted direct routes. | Protect password exchange with a secure outer channel outside loopback. Restrict UDP sources, bind lifetime to the TCP control connection and discard unsupported fragments per [RFC 1928](https://www.rfc-editor.org/rfc/rfc1928#section-7). |
| Fixed TCP and UDP | A listener maps to one approved target. UDP uses bounded per-client mappings, reply source validation, idle expiry and datagram limits. | No generic UDP over ordinary SSH or CONNECT. No public unauthenticated raw forward. No UDP fallback from a tunnel-only route. |
| TLS tunnel | One verified TLS connection per fixed-target stream. Validate DNS identity, the CA chain and time validity with TLS 1.2 or 1.3. Use client certificates on remote wrapped gateways. | Do not pool arbitrary streams. No insecure verification switch, 0-RTT replay or plaintext downgrade. |
| SSH | Verify a dedicated known-hosts entry before authenticating. Multiplex [direct TCP channels](https://www.rfc-editor.org/rfc/rfc4254#section-7.2) through a restricted account. Bound channels per connection. | Pool key includes route, authenticated identity, host-key policy, interface and configuration generation. No shell, agent forwarding or arbitrary SSH options. |
| SSH over TLS | A verified outer connection terminates at the controlled gateway. It connects to a fixed SSH endpoint. The client independently verifies the inner SSH identity. | A valid outer certificate does not establish SSH identity. |
| SSH over WebSocket | Use RFC 6455 binary messages over WSS, bounded queues, ping/pong and proper close handling. Accept plain WS only in isolated loopback interoperability tests. | No text frames, redirects, inherited system proxy, compression or arbitrary target selection. Preserve the ordered byte stream across frame boundaries. |

### Wrapped SSH feasibility test

[AsyncSSH's tagged client API](https://github.com/ronf/asyncssh/blob/f5aa2026590fdd0b18303bd4373028119dc477bd/asyncssh/connection.py#L9438-L9444) accepts an already-connected socket. It does not promise to accept a TLS stream or WebSocket object in its place. [Socket initialization](https://github.com/ronf/asyncssh/blob/f5aa2026590fdd0b18303bd4373028119dc477bd/asyncssh/connection.py#L1402-L1416) and [known-host matching](https://github.com/ronf/asyncssh/blob/f5aa2026590fdd0b18303bd4373028119dc477bd/asyncssh/connection.py#L3613-L3634) must be tested together.

In Phase 2, first prove an isolated, connected socket bridge between the SSH client and a bounded outer transport. Evaluate platform support for the socket family, closure and flow control. Use an explicit route-specific host-key alias and trust store. A bridge's local peer address must never become the SSH trust identity. Test the wrong host key behind a valid outer certificate. If the library or OS cannot enforce the intended identity, disable the mode on that platform. Do not ship it as verified.

## Recovery contract

**Recover availability for fresh requests.** A broken TCP stream can have an unknown amount of acknowledged application data. Recreating SSH, TLS or a WebSocket cannot tell the engine which bytes an application processed. Close affected sessions visibly. Never replay writes, repeat HTTP requests or splice disconnected streams. Application-level resumption requires a protocol designed for it.

### What happens after a disconnect

```mermaid
flowchart TD
    A["Route stops responding"] --> B{"What failed?"}
    B -->|"Identity or policy"| C["Block route and report"]
    B -->|"Single channel"| D["Close affected stream"]
    D --> E{"Shared transport healthy?"}
    E -->|"Yes"| F["Keep other channels alive"]
    E -->|"No"| G["Retire old connection"]
    B -->|"Transport or network"| G
    G --> H{"Usable network?"}
    H -->|"No"| I["Wait for network event"]
    I --> H
    H -->|"Yes"| J["Apply retry budget and backoff"]
    J --> K["Select approved endpoint"]
    K --> L{"Trust and route checks"}
    L -->|"Trust failure"| C
    L -->|"Temporary failure"| H
    L -->|"Passed"| M["Accept fresh requests"]
```

| State | Entry | Exit |
|---|---|---|
| Stopped | Explicit stop or disabled configuration | Explicit start validates configuration and acquires ownership. |
| Waiting for network | No eligible interface or usable route | A debounced route change or bounded recheck allows one dial. |
| Connecting | One attempt owns the current generation | Verified handshakes advance to checking. Retryable failures enter backoff. Trust failures block. |
| Checking | Transport is up | A permitted test through that route establishes readiness. Failure closes the candidate. |
| Ready | Requests may use the route | EOF or reset retires the connection immediately. Missed heartbeats enter degraded state. |
| Degraded | Evidence is stale or a heartbeat was missed | A successful check restores readiness. Repeated misses retire the route and trigger selection. |
| Backoff | Transient network or service failure | A timer, eligible route change or authorized operator restart allows one bounded attempt. |
| Blocked | Authentication, host key, certificate, configuration or policy error | Require corrected credentials, trust or policy and revalidation. No automatic downgrade or credential loop. |
| Draining | Stop, reload or planned failback | Refuse new leases, allow bounded completion, then close and await all tasks. |

Use one supervisor per logical route group. A generation number changes after configuration replacement, reset or stop. A stale attempt must close its resources before it can publish state. A failed destination channel does not automatically invalidate the shared SSH connection. Check the transport before disrupting unrelated clients.

### Proposed starting values

| Control | Initial value | Why and how to verify |
|---|---|---|
| Deadlines | 5 s DNS, 10 s TCP, 12 s TLS or WebSocket, 15 s SSH, 30 s total setup | The remaining total bounds each stage. Attribute timeouts to the correct stage. |
| Health | Idle probe every 30 s, 5 s response window, three missed checks | Use SSH keepalive or WebSocket ping on a persistent link. Periodically verify a dedicated application endpoint through the selected route. Avoid duplicate heartbeat loops. |
| Backoff | After failure number n starting at 1, ceiling = min(60 s, 1 s × 2^(n−1)). Sample between half the ceiling and the ceiling. | Clamp the exponent. Reset the counter after 60 s of stable health. Use monotonic time and a seeded random source in tests. |
| Retry budget | At most six connection attempts per route group in any 60 s window | Include manual wake-ups and backup attempts. After exhaustion, wait for budget before retrying. Stop cancels the timer. |
| Server selection | Two transient failures before trying an authorized backup, 60 s primary cooldown and two passing primary probes before failback | Backups have their own trust material and must satisfy the same policy. No failover on authentication or trust errors. Never preempt healthy active streams for failback. |
| Mobile events | Debounce 2 s, correlate interface, address and default route, retire stale DNS and pool entries | Prefer event notifications. Poll at a bounded interval where unsupported. Check route health when only the radio label changes. |
| Resource budget | 128 client slots, 16 concurrent handshakes, 32 KiB per relay read, 256 UDP mappings, 60 s UDP idle expiry, 10 s drain | Eight MiB is the arithmetic for one read buffer in each direction at 128 sessions. Total RSS also includes TLS, queues, runtime and kernel overhead. Measure separately. |

A raw TLS or TCP payload has no universal heartbeat. Never inject probe bytes into it. Use independent authenticated probes to an operator-owned destination, passive EOF and timeout signals, and TCP keepalive where supported. If no probe is configured, distinguish transport availability from verified end-to-end health. Avoid automatic public IP lookups. Log a changed-address event without storing the address.

### Process and administrative controls

- Use an OS-held instance lock scoped to the configuration. Acquire it before opening listeners. Keep an explicit stopped state so the watchdog cannot undo an operator stop.
- Use [systemd service supervision](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html) for process failure on Linux. Send watchdog notifications only while the event loop and supervisor advance. A carrier outage leaves the process alive with readiness false. Configure restart throttling. In Docker use one process owner and separate readiness and liveness probes.
- Limit external listeners to explicitly enabled, authenticated configurations with source and destination allowlists. Deny loopback, link-local, private, multicast, metadata and management targets by default. Make lab exceptions narrow and explicit. Block access to the dashboard from proxy routes.
- Keep a separate loopback-only management listener. Require an authenticated session, same-origin checks, CSRF protection, short-lived sessions, rate limits and operator roles. Restrict changes to allowlisted fields. Require re-authentication for sensitive actions. No arbitrary shell, file paths or URLs.
- Store secrets outside TOML using protected files, OS facilities or explicit environment references. Use restrictive permissions, reject unsafe files, redact source data before formatting and never return secrets through configuration APIs. Back up non-secret configuration and secret references only.
