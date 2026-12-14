# Verification plan and mobile compatibility

[Overview](../README.md) · [Architecture](ARCHITECTURE.md) · [Delivery plan](ROADMAP.md)

**Phase 5 update.** The [candidate report](PHASE-5.md) includes the executed tests, benchmarks and remaining field checks. See the [console and deployment record](PHASE-4.md) for operator, hardware simulation and packaging coverage. See [core tests](PHASE-2.md) for executed portions of P1–P12 and O1 and [recovery trials](PHASE-3.md) for R1–R6 coverage and limits. The cases below describe the full intended coverage. No Loop account, modem, profile, mobile network, third-party server or live tunnel was used in Phase 1. GitHub source retrieval and document checks cannot demonstrate protocol compatibility.

## Loop eSIM investigation

[Loop eSIM](https://www.loopesim.com/) is a possible provider match. Its public catalog includes Pakistan and describes QR-based installation. That evidence does not identify the user's specific plan, establish permission for tethering or tunneling, or demonstrate an API for managing profiles. [LoopDL's travel service](https://www.loopdl.co.uk/legal/travel-esim-terms-and-conditions) illustrates why a similar name is insufficient to identify a product.

Before a field run, record the confirmed provider domain, plan restrictions, country, device model, OS, firmware, active data line and test authorization. Use an active paid or otherwise authorized connection and an owned test server. Do not collect QR codes, matching IDs, phone numbers, IMSI, ICCID, IMEI, EID, account credentials or precise location. If the provider disallows the proposed test, record it as ineligible.

| Environment | What the engine can try to observe | What still requires independent proof |
|---|---|---|
| Laptop using a phone hotspot or USB tether | Host interface, route, address change, DNS and tunnel quality | The laptop may see only Wi-Fi or Ethernet. A working tunnel cannot identify the active SIM, radio technology or eUICC access. |
| Linux host with a supported USB modem | [ModemManager D-Bus](https://www.freedesktop.org/software/ModemManager/doc/latest/ModemManager/gdbus-org.freedesktop.ModemManager1.Modem.html) exposes state, bearers, technology and signal where available. | Validate signals, permissions and firmware for each device. Use one device owner. Avoid competing direct QMI/AT operations while another controller owns it. |
| Linux host with a compatible eUICC reader | An authorized local profile assistant may provide masked inventory and supported changes. | A reader can manage profiles without carrying IP traffic. Verify card and adapter support separately from the modem. |
| Android | [EuiccManager](https://developer.android.com/reference/android/telephony/euicc/EuiccManager) defines platform operations and authorization checks. | A Python process on a PC cannot assume carrier privileges. Use the approved device interface and user consent where required. |
| iPhone | [Apple cellular provisioning API](https://developer.apple.com/documentation/coretelephony/ctcellularplanprovisioning) describes the platform integration. | A tethered connection grants no generic profile-management authority. Leave unsupported operations unavailable. |
| Windows | Host route and interface monitoring, authorized tunnel and local UI tests | Test native socket, trust store, process lock and shutdown behavior. Do not mark Linux-specific modem management as supported. |
| Linux VPS or ordinary Docker deployment | Gateway and process metrics | Do not infer the cellular device's signal, identity or IP change from a server-side connection alone. |

[EuiccBridge reports its own hardware testing](https://github.com/Cat0513/euiccbridge/blob/0abd4470f432b8e2426171935c4aae868bb9a3b2/README.md#L195-L205) on an EC25/EG25-class USB modem. Use this to shortlist lab equipment. Loop eligibility, 5G and our own device compatibility still require separate evidence.

### Field runs

| ID | Required setup and action | Success evidence |
|---|---|---|
| M1 | Establish a non-cellular baseline, then repeat with an authorized physical SIM over each locally available 3G, LTE and 5G connection. | Record each radio separately with independent device evidence, address family, fresh request, response checksum and latency. Mark unavailable generations untested. |
| M2 | Repeat M1 using the confirmed Loop product. Disable alternative data paths temporarily on the owned test device, where safe. | Confirm the intended data route carried the test. Record operator, test mode and network generation without subscriber identifiers. |
| M3 | Compare phone tethering and a directly attached supported modem. Test a brief user-controlled disconnect, reconnection and an address change. | Record separate times for network return, transport readiness and first successful new request. No process restart or duplicate transfer. |
| M4 | Transition between permitted Wi-Fi and cellular networks, then between available radio generations. Repeat with IPv4, IPv6 and a real IPv6-only or NAT64 network where available. | Verify egress policy and DNS path after every change. Record continuity, clean failure or recovery honestly for each combination. |
| M5 | With a supported local device, read masked inventory. Confirm a change only on an explicitly authorized test profile with a separate recovery path. | Confirm the intended device and final active profile after rediscovery. Re-check data service independently. No automatic profile write on tunnel failure. |
| M6 | In the device simulator, interrupt a profile operation, replace the device identity, revoke permission and attempt concurrent operations. | No repeat write, stale operation, unmasked value or second controller. Report unknown state until a read establishes the outcome. |

If real hardware or network access is absent, retain an **unverified** status for that combination. Emulator results and desktop connectivity tests count only for their recorded environment.

## Local protocol matrix

Use a closed test network with client, engine, independently configured SSH server, controlled TLS/WS gateways, echo and HTTP origins, a private CA, synthetic credentials and isolated DNS. Deny external egress. Generate temporary keys per run and discard them after testing. Compare bytes or a digest at both endpoints. Capture sanitized counters and timestamps, never user traffic.

| ID | Mode | Positive check | Negative and cleanup checks |
|---|---|---|---|
| P1 | TCP | Bidirectional echo, slow consumer, half-close, IPv4 and IPv6, multiple listeners | Refused connection, cancellation, timeout and bind conflict leave no listener or task leak. |
| P2 | HTTP | Absolute-form GET and streamed POST, body length, chunking and response framing | Deny mismatched authority and ambiguous framing. Never forward proxy credentials. |
| P3 | CONNECT | A client completes its own verified TLS session through a tunnel. | A denied port or failed dial gets no success response. No target certificate substitution. |
| P4 | HTTPS proxy | Independently verify the proxy TLS leg and a CONNECT destination TLS leg. | Fail wrong proxy name, expired proxy certificate and invalid client credentials before egress. |
| P5 | SOCKS4 | Restricted IPv4 CONNECT with split handshake input | Reject BIND, unsupported extensions and non-loopback exposure. |
| P6 | SOCKS5 TCP | Authenticated IPv4, IPv6 and domain CONNECT with an independent client | Deny failed auth, missing methods, invalid address fields and failed upstream connection. |
| P7 | UDP | Fixed-target direct datagrams preserve message boundaries and reply mapping. | Unknown sources, oversize datagrams, expiry and mapping exhaustion stay bounded. |
| P8 | SOCKS5 UDP | Create UDP ASSOCIATE, exchange replies and close the TCP control connection. | Reject stray sources and fragments. Relay closes with control socket. No datagram reaches a direct path under SSH-only policy. |
| P9 | TLS tunnel | Test TLS 1.2 and 1.3 separately with verified trust and a controlled echo peer. | Reject legacy versions, untrusted issuer, wrong identity and expired certificates. No downgrade or byte replay. |
| P10 | SSH | Two independent channels share one verified session. Compare traffic and release both. | Refuse changed host keys and invalid credentials. A denied channel must leave a healthy unrelated channel usable. |
| P11 | SSH over TLS | Independently verify gateway mTLS, SSH host identity and successful forwarding. | Test wrong outer certificate and wrong inner key separately. Drop the outer link and verify cleanup. |
| P12 | SSH over WS and WSS | Validate RFC 6455 upgrade, binary fragmentation, ping/pong, close, backpressure and end-to-end SSH bytes. | Reject raw upgrade-only bridges, text messages, redirects and oversized messages. Plain WS stays in the local lab. |

Repeat applicable cases with IPv4-only, IPv6-only and dual-stack fixtures. Test direct and tunneled routes separately. Include a second client implementation such as curl or OpenSSH where supported. Record the protocol, version and route for every result.

## Recovery and operational tests

| ID | Fault or action | Required outcome |
|---|---|---|
| R1 | Drop TCP, TLS, SSH and WSS separately during a numbered upload. | Old sessions end visibly. After repair a fresh transfer succeeds. The origin records no repeated bytes or duplicate request. |
| R2 | Leave the port open but suppress replies. Then block only the health target. | Liveness, transport and service readiness diverge correctly. No restart storm or injected payload bytes. |
| R3 | Simulate DNS failure, rapid interface events, address replacement, sleep/wake and a long offline interval. | One live dial per group, bounded attempts, discarded stale completions, no old DNS reuse. |
| R4 | Fail the primary, recover it, then fail every approved route. | Verify backup identity before switching. Respect cooldown. No direct egress, implicit fallback or disruption of healthy backup sessions. |
| R5 | Present invalid trust or credentials and later correct them. | Block retries, surface a redacted cause, revalidate only after correction. No backup switch on a trust error. |
| R6 | Stop during handshake, backoff and drain. Restart, kill a worker, stall the event loop and start a duplicate process. | Manual stop persists, only one owner binds, watchdog restores process failure within configured limits. Network loss alone leaves the process running. |
| O1 | Attempt access without credentials, use a viewer for a write, exceed quotas and target restricted addresses through local DNS fixtures. | Deny before egress. Include IPv4-mapped IPv6, DNS changes and dashboard self-access. |
| O2 | Apply a valid configuration, try an invalid revision, then restore a backup and rotate a certificate. | Preserve the last healthy revision on failure. Verify permissions, no secret export and uninterrupted unrelated listeners. |
| O3 | Compare UI totals with fixture counters. Disconnect one selected client, restart one route and slow down the event consumer. | Accurate directional totals, no cross-client impact, bounded event backlog, no secret values in API, logs, errors or backup. |
| O4 | Install, reboot, upgrade, roll back and uninstall on clean Ubuntu and Debian VMs. Repeat isolated Docker startup and Windows smoke tests. | Verify least privilege, localhost exposure, service ownership, persisted config and no changes to host SSH login policy. |

### Measurements and proposed thresholds

Use a controllable clock for retry tests and an isolated TCP fault injector such as [Toxiproxy](https://github.com/Shopify/toxiproxy). Use separate UDP fixtures. Simulated resets cannot establish real carrier behavior.

- **Recovery timing.** Collect at least 30 trials per fault. Report timestamps for fault, detection, independent route restoration, verified readiness and first successful fresh request. Report p50, p95, maximum and failures. Target p95 within 10 seconds after a signaled network return in the local lab when retry budget remains and the test server is immediately ready. Report cooldown, exhausted-budget and silent-loss cases separately.
- **Retry behavior.** For a ten-minute outage, verify the configured rolling attempt cap, jitter range, stability reset and one in-flight dial. No attempts after stop. The configured idle probes have a different detection budget from explicit disconnects.
- **Load.** On a documented 2-vCPU, 1 GiB Linux test VM, measure at 1, 32 and 128 sessions, then exceed the cap. Record throughput, latency, CPU, RSS, open descriptors, tasks, queue depth and bytes spent on probes. Compare with the same direct fixture without the engine. Keep TLS and SSH numbers separate.
- **Soak.** Run 1,000 disconnect/reconnect cycles and an eight-hour mixed workload. After drain, require zero orphaned sessions and a return to baseline task and descriptor counts after accounting for deliberate pools. Investigate sustained RSS growth and any RSS over 256 MiB at 128 sessions. Treat these as proposed lab criteria, never published measurements.
- **Record.** For each run retain the commit, build and dependency digests, OS, device and test topology, configuration revision, case ID, expected and actual behavior, redacted evidence and outcome. Allowed outcomes are passed, failed, blocked and unrun. A skipped case cannot support a compatibility claim.
