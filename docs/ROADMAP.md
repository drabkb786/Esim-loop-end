# Five-phase delivery plan

[Overview](../README.md) · [Research](PHASE-1.md) · [Architecture](ARCHITECTURE.md) · [Verification cases](VERIFICATION.md)

**Current milestone · Phase 4 implemented with hardware validation pending.** See [the test record](PHASE-4.md) for measured scope and open coverage. Phase 5 remains ahead. Task IDs connect implementation decisions to observable results. No version, publication date or performance result is promised.

| Phase | Deliverable | Completion evidence | State |
|---|---|---|---|
| 1 · Research | Source comparison, license decisions, architecture and test design | Pinned sources, documented limits and reproducible file inventory | Complete for static research |
| 2 · Engine | Usable local proxy, forwards, verified transports and gateway | [Local evidence for P1–P12 and O1](PHASE-2.md) | Alpha implemented, further coverage pending |
| 3 · Recovery | Supervised routes, health monitoring, failover and process recovery | [Measured local faults and R1–R6 coverage](PHASE-3.md) | Alpha implemented, device and deployment validation pending |
| 4 · Management and deployment | Web UI, diagnostics, device adapters and packages | [O2–O4 coverage and device limits](PHASE-4.md) | Alpha, physical devices unverified |
| 5 · Release | Audited source, install guide, verified binaries or packages and release notes | Repeatable clean installs, security reports, soak results and signed-off support matrix | Planned |

## Phase 1 · Research and source analysis

| Completed work | Evidence |
|---|---|
| Confirmed destination and retrieved all eight requested GitHub trees. Checked Sigmo availability and release identity. | [Comparison and repository snapshots](PHASE-1.md) |
| Read selected implementation, test, dependency and license files. Compared relevant tags with default branches. | [Machine-readable file inventory](research/sources.json) |
| Investigated seven more projects and identified old version floors, restrictive licenses and integration costs. | [Dependency decisions](DEPENDENCIES.md) |
| Defined protocol boundaries, recovery semantics, security controls and initial tuning values. | [Architecture](ARCHITECTURE.md) |
| Investigated Loop identification and OS device interfaces. Separated simulated tests from physical evidence. | [Mobile compatibility and verification](VERIFICATION.md) |

The initial repository was empty. Phase 1 initializes documentation on `main`. It does not include executable scaffolding or copied source. The unresolved items below inform development and release decisions.

## Phase 2 · Core engine

Build one tested data path at a time. Each change should include failure tests, cleanup checks, configuration validation and updated support status.

| ID | Implementation work | Acceptance evidence |
|---|---|---|
| 2.1 | Establish `pyproject.toml`, a `src/esim_loop_end` package, CLI, test layout and CI. Model listeners, destination policies, upstream profiles, health targets, limits, secret references and configuration revisions with typed settings. | Parse a minimal safe TOML file, reject unknown keys, overlapping ports, missing secrets and insecure exposure. A configuration check opens no listener and prints no secret. |
| 2.2 | Implement scoped instance ownership, start/stop lifecycle, fixed TCP forwarding, dual-stack addressing, backpressure, deadlines, admission control and exact byte counters. | P1 and O1 on two loopback listeners. Stop under load, release ports and confirm cleanup. |
| 2.3 | Add HTTP/1.1 parsing, CONNECT, inbound proxy TLS and verified fixed-target TLS streams. Use a private lab CA. | P2–P4 and P9, including independent proxy and destination certificate checks. |
| 2.4 | Implement restricted SOCKS4 CONNECT, authenticated SOCKS5 CONNECT and an isolated datagram path. Bind UDP association lifetime to its control connection. | P5–P8 and O1. Reject any unsupported protocol and route combination before binding. |
| 2.5 | Add a shared SSH connection per route and security context. Verify known hosts, enforce channel quotas and propagate channel errors to the correct client. | P10 with an independent SSH server and negative trust cases. |
| 2.6 | Prove the wrapped-SSH socket and identity boundary. Add fixed-target gateway roles for TLS and framed WebSockets, with mutually authenticated remote transport. | P11–P12. Require independent proof of the inner key, outer certificate, clean closure and flow control. Keep failing platform combinations disabled and recorded. |
| 2.7 | Publish a minimal local configuration guide, example configurations without credentials, diagnostics and a current mode-by-mode test table. | A clean environment can run only the documented modes. No untested capability is advertised as available. |

**First implementation increment.** Combine 2.1 with a narrow slice of 2.2. Run two local TCP listeners against owned echo fixtures. Allow one principal and target, reject out-of-policy traffic, transfer known bytes in both directions, stop and rebind the ports. Finish this before adding HTTP or SSH. This validates the lifecycle shared by every subsequent protocol.

### Proposed module ownership

| Package area | Owns | Boundary |
|---|---|---|
| `config` and `policy` | Immutable settings, secret references, identity and destination rules | No network or device side effects during validation |
| `listeners` and `protocols` | Bind lifecycle, parsing, replies and request normalization | No upstream selection inside parsers |
| `relay` and `transports` | Byte streams, datagrams, TLS, SSH and WebSocket adapters | No independent retry loops |
| `routes` and `recovery` | Route eligibility, pooling, generation, deadlines, probes and failover | One authority for connection attempts |
| `gateway` | Controlled outer transport termination and a fixed SSH backend | No dynamic destination supplied by the client |
| `mobile` | Read-only network state, device capabilities and local consented changes | No subscriber secrets passed to the proxy |
| `telemetry` and `management` | Bounded events, aggregate counters, authenticated actions and snapshots | No payload capture, unrestricted commands or direct socket manipulation |
| `runtime` and `cli` | Startup, shutdown, instance lock, signals and service integration | One runtime owner per instance |

## Phase 3 · Recovery on unstable networks

| ID | Implementation work | Acceptance evidence |
|---|---|---|
| 3.1 | Add the route state machine, monotonic deadlines, stale-attempt rejection, jitter, cancelable timers and a rolling retry budget. | R3 and R6 with a deterministic clock. Stop always wins against a concurrent reconnect. |
| 3.2 | Distinguish network loss, failed destination, dead peer, key mismatch and configuration error. Configure TCP keepalive, SSH keepalive, WS ping/pong and a controlled application probe. | R1, R2 and R5. A live process with unusable forwarding cannot appear fully healthy. |
| 3.3 | Monitor interface, IP, DNS context and default-route changes. Debounce duplicate events, drain outdated connections and revalidate the new network. | R3, then M3–M4 when hardware is available. Keep healthy sessions when only the radio label changes. |
| 3.4 | Implement authorized backup selection, per-server trust policy, cooldown and gradual return to primary. | R4 and R5 with two owned endpoints and a denied direct route. |
| 3.5 | Separate process crash supervision from per-route recovery. Add graceful shutdown and duplicate-instance prevention on Linux and Windows. | R6 under SIGTERM, simulated crash, forced stall and duplicate launch. |
| 3.6 | Run repeated TCP resets, delayed replies, one-way loss, DNS outages and certificate rotation. Retain sanitized timings and resource trends. | R1–R6 with failures reported alongside p50, p95 and maximum recovery times. |

**Exit condition.** A transient outage must permit new requests after recovery without restarting the whole application. Interrupted requests must fail visibly without replay. Trust failures must remain blocked until corrected.

## Phase 4 · Dashboard, cellular support, optimization and deployment

| ID | Deliverable | Acceptance evidence |
|---|---|---|
| 4.1 | Collect per-listener and per-route status, uptime, latency, TLS and SSH state, upload/download totals, process CPU and RSS, client counts, retry history and redacted live events. | O3. Use distinct unavailable, stale and zero values. A slow dashboard cannot stall relays. |
| 4.2 | Build a small local web panel with a status overview, client list, disconnect action, listener and tunnel controls, logs and configuration revisions. Use read-only and operator roles. | O1–O3. Test access control, CSRF, session expiry, reconnecting event streams and confirmation of disruptive actions. |
| 4.3 | Add validation, preview of changes, atomic configuration replacement, backup, restore and rollback. Maintain a separate management process or control lifecycle so the panel can restart a stopped data engine. | O2. Invalid changes preserve active configuration and the last usable admin session. |
| 4.4 | Add generic network observation and a capability-detected Linux ModemManager reader. Report signal freshness, registration, bearer, IP family and technology only when supported. | M1–M4. Desktop and VPS operation remain usable without a modem. |
| 4.5 | Add an optional device-side profile adapter. Start with masked inventory, then explicit supported enable or switch actions with local authorization, device lock, final-state readback and an offline recovery path. | M5–M6. Treat profile download and deletion as separately reviewed capabilities. Never use a profile change as an automatic reconnect action. |
| 4.6 | Benchmark buffer sizes, number of tasks, backpressure, SSH channel reuse, CPU, RAM, idle data use and cleanup under load. | Compare repeated runs against the direct baseline and publish the chosen settings and limitations. |
| 4.7 | Provide a non-root Dockerfile, Compose profiles, a versioned Ubuntu/Debian installer, a systemd service with boot startup and a Windows operating guide. | O4 on fresh environments. Check safe defaults, repeatable installation, upgrade, uninstall and rollback. |

### Deployment boundaries

- **Linux client or VPS.** Detect OS and dependencies, verify the package digest, create a dedicated service identity, validate before activation, preserve existing configuration and restrict filesystem access. Support dry run, backup, restore and explicit startup. Do not rewrite the host SSH daemon.
- **Containers.** Publish ports on host loopback by default, drop unnecessary capabilities, use a read-only filesystem where possible and mount secrets separately. Keep host device and system-bus access out of the default Compose profile.
- **Windows.** Validate the stable user-mode features first. Document how the process starts and stops, which trust store it uses and any modem or transport exclusions. Packaging as a Windows service requires a tested service lifecycle.

## Phase 5 · Audit and stable release

1. **Review scope.** Trace each requirement to a commit, test and user-facing status. Remove dead code, unused packages and unfinished paths. Follow the requested source style and retain mandatory copyright and license notices.
2. **Automate checks.** Run linting, type checks, unit and integration suites on Linux and Windows across supported Python versions. Use isolated protocol fixtures. Run container and clean-install checks separately. Pin CI actions and grant minimal permissions.
3. **Audit security.** Inspect authentication, credentials, TLS and SSH trust, parser bounds, route isolation, privilege boundaries, dependencies and release artifacts. Attach scanner versions, dates and resolution records. Block release on unresolved critical issues.
4. **Test stability.** Execute the full fault matrix, concurrency tests, resource soak, backup recovery and device runs for every advertised environment. Publish limitations precisely. A simulated result cannot stand in for physical Loop validation.
5. **Prepare distribution.** Select the project license with the owner. Include third-party notices, dependency locks, SBOM, checksums, versioned examples, deployment instructions, troubleshooting, changelog and rollback procedures.
6. **Publish only verified scope.** Build a release candidate from a clean tagged commit, reinstall the artifacts and verify checksums and tests. Promote the tested commit to a stable GitHub release only after the required evidence is present. Record unsupported combinations and known issues.

## Open decisions and dependencies

| Decision | Working assumption | When it must be resolved |
|---|---|---|
| Project license | No license selected or third-party implementation imported during research. | Before licensing or redistributing code. |
| Provider and hardware | Loop is a candidate name. No specific subscription, device, entitlement or radio generation has been verified. | Before M2–M5 and any compatibility claim. |
| Gateway availability | Local fixtures first, later an authorized server with independently verified TLS and SSH identities. | Before external interoperability and failover tests. |
| Performance budget | The proposed lab thresholds are adjustable after a measured baseline. | Before making speed, memory or scale claims. |
| Platform support | Linux first, Windows per tested capability. Profile changes require a supported local interface. | Before marking each mode supported. |
