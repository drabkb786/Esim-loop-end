# Phase 1 · Source review and recommendations

**13 December 2026 · Static analysis complete.** The most useful combination is a new asyncio relay, separate SSH and TLS transports, and a supervisor that can test a route from the client's side. Keep the modem optional. A laptop tethered to a phone can use its connection even when the phone exposes no SIM management interface.

[Roadmap](ROADMAP.md) · [Architecture](ARCHITECTURE.md) · [Dependency and license review](DEPENDENCIES.md) · [Test plan](VERIFICATION.md) · [Source inventory](research/sources.json)

## Evidence and limits

GitHub returned all eight requested default branches and their complete recursive trees, totaling 7,276 entries including directories. The review fetched 104 selected files at those commits, plus 32 files from seven additional projects. Seventeen more file reads sampled tagged revisions. The [inventory](research/sources.json) records every path, byte count, Git blob ID, pinned commit, tag comparison and branch date. The fetched contents matched their tree entries by size and Git blob hash.

The review focused on protocol handlers, transport ownership, failure paths, OS integration, manifests, notices and representative tests. Phase 5 includes an audit of the new engine. Phase 1 did not install or execute upstream software, run live traffic, change a SIM, scan a server or benchmark a protocol. A source observation describes the pinned version only.

| Requested source | Branch and commit | Commit date UTC | Files fetched | Comparison tag |
|---|---|---|---:|---|
| [qwj/python-proxy](https://github.com/qwj/python-proxy/tree/c3a8446c415d53a7a8addfbc5ea37ea27de80504) | master · c3a8446c4 | 2024-11-16 | 10 | [2.7.9](https://github.com/qwj/python-proxy/tree/09d4752f17ed6787e1a073c93980eec019887ee3) |
| [SSLRI/tunnelctl](https://github.com/SSLRI/tunnelctl/tree/fbb6b4e8c6ceddb64b0ea02dd91c029d3dcd0fbd) | main · fbb6b4e8c | 2026-08-21 | 11 | — |
| [chrisdeutsch/pyautossh](https://github.com/chrisdeutsch/pyautossh/tree/3dd7bd32c84d92e0574b6b50eacf6d5f6a051d86) | master · 3dd7bd32c | 2025-05-24 | 7 | [v0.3.1](https://github.com/chrisdeutsch/pyautossh/tree/db83dabb92b24ff8bb1f3e7696ba31694c41f15c) |
| [goodboys-ai/tunneld](https://github.com/goodboys-ai/tunneld/tree/567803eb6581d03964899b2b84198f142bafb838) | main · 567803eb6 | 2026-11-02 | 12 | [v0.3.2](https://github.com/goodboys-ai/tunneld/tree/567803eb6581d03964899b2b84198f142bafb838) |
| [yibaiba/hideck](https://github.com/yibaiba/hideck/tree/d10d7769a7dc9f7370fdb29c9f48b204f83930a0) | main · d10d7769a | 2026-12-07 | 17 | [v2.1.46](https://github.com/yibaiba/hideck/tree/c46616c691d9c46a0aa32bba86eab6f8735b0d8b) |
| [MengMengCode/VoCat](https://github.com/MengMengCode/VoCat/tree/a5d61ce24c6c48404881c4b6f6dc392c28fb64ac) | master · a5d61ce24 | 2026-12-10 | 18 | [v0.4.8](https://github.com/MengMengCode/VoCat/tree/54302ce166701c46d1b67797aa84842ed450c85c) |
| [Cat0513/euiccbridge](https://github.com/Cat0513/euiccbridge/tree/0abd4470f432b8e2426171935c4aae868bb9a3b2) | main · 0abd4470f | 2026-07-18 | 14 | — |
| [damonto/sigmo](https://github.com/damonto/sigmo/tree/21991b94dfcfdc56de55265c3c7135fe28f7d06f) | main · 21991b94d | 2026-12-11 | 15 | [v5.0.2](https://github.com/damonto/sigmo/tree/21991b94dfcfdc56de55265c3c7135fe28f7d06f) |

A dash means no comparison tag was selected. Tag contents can differ from the default branch. For example, PyAutoSSH changed its packaging layout and Python floor after the sampled tag. All file links below refer to immutable revisions.

## Feature and architecture comparison

| Project | Data path visible in source | Lifecycle and recovery | Mobile and operations | Decision |
|---|---|---|---|---|
| python-proxy | Async HTTP, CONNECT, SOCKS4/5, SSH, TLS and datagram handlers | Shared SSH setup, scheduled route selection, reachability flag | CLI, multiple listeners, no modem layer in the reviewed path | Use its breadth to define independent protocol tests |
| TunnelCTL | Host OpenSSH, stunnel and a Python stream bridge | systemd restarts services, timer enforces account policy | Linux host installer and backup utilities | Separate gateway services and process supervision |
| PyAutoSSH | External SSH client | Wait for child exit, fixed-delay retry | CLI with a small dependency footprint | Keep the simple lifecycle, replace timing and health logic |
| tunneld | OpenSSH local, dynamic SOCKS and remote forwarding | One watcher per tunnel, capped backoff, batch shutdown | TOML, local IPC, per-forward status | Strongest supervisor reference |
| HiDeck | Interface-bound HTTP and SOCKS5, byte counters | Health snapshots, grace periods, coordinated device work | QMI, MBIM, PC/SC, eSIM, Vue dashboard | Observe behavior only, exclude its code and assets |
| VoCat | Interface-specific HTTP and SOCKS5 CONNECT | Device events, process locking and readiness checks | Cellular device controller, eUICC logic, React dashboard | Exclude from integration and deployment |
| EuiccBridge | Local Python controller around external tools | Device lock, diagnostics, confirmed operations | AT, QMI, lpac and USB topology | Useful model for an optional device adapter |
| Sigmo | HTTP, SOCKS5 and UDP association | Profile final-state verification after modem resets | Go API, eUICC, QMI and MBIM | Strongest profile-recovery reference, no bundled binary |

### 1. qwj/python-proxy

The [scheduler](https://github.com/qwj/python-proxy/blob/c3a8446c415d53a7a8addfbc5ea37ea27de80504/pproxy/server.py#L47-L62) filters routes by health and rules, then selects the first available, round-robin, random or least-loaded route. The [health loop](https://github.com/qwj/python-proxy/blob/c3a8446c415d53a7a8addfbc5ea37ea27de80504/pproxy/server.py#L132-L153) periodically attempts to open a connection. The [SSH adapter](https://github.com/qwj/python-proxy/blob/c3a8446c415d53a7a8addfbc5ea37ea27de80504/pproxy/server.py#L619-L655) shares initial setup and opens a channel for each destination. This is a good reason to share an authenticated SSH connection per route and security identity.

The [TCP selection](https://github.com/qwj/python-proxy/blob/c3a8446c415d53a7a8addfbc5ea37ea27de80504/pproxy/server.py#L81-L88) and [UDP selection](https://github.com/qwj/python-proxy/blob/c3a8446c415d53a7a8addfbc5ea37ea27de80504/pproxy/server.py#L118-L123) can choose direct egress when no scheduled route matches. A tunnel-required listener must instead return an explicit failure. The [SSH setup](https://github.com/qwj/python-proxy/blob/c3a8446c415d53a7a8addfbc5ea37ea27de80504/pproxy/server.py#L626-L636) suppresses host verification, while the [TLS builder](https://github.com/qwj/python-proxy/blob/c3a8446c415d53a7a8addfbc5ea37ea27de80504/pproxy/server.py#L771-L779) distinguishes verified and unverified modes. Esim Loop End should expose only verified remote modes. Avoid the [private stream modifications](https://github.com/qwj/python-proxy/blob/c3a8446c415d53a7a8addfbc5ea37ea27de80504/pproxy/server.py#L9-L18).

The [SOCKS address reader](https://github.com/qwj/python-proxy/blob/c3a8446c415d53a7a8addfbc5ea37ea27de80504/pproxy/proto.py#L16-L30) handles IP and domain forms. The [SOCKS5 stream path](https://github.com/qwj/python-proxy/blob/c3a8446c415d53a7a8addfbc5ea37ea27de80504/pproxy/proto.py#L225-L255) accepts CONNECT and writes a success reply during parsing. Separate datagram helpers alone do not prove a complete UDP ASSOCIATE lifecycle. Delay success until the outbound connection is usable and test control-channel closure separately. [HTTP handling](https://github.com/qwj/python-proxy/blob/c3a8446c415d53a7a8addfbc5ea37ea27de80504/pproxy/proto.py#L313-L329) motivates distinct tests for a tunnel and ordinary HTTP forwarding.

### 2. SSLRI/tunnelctl

[Transport configuration](https://github.com/SSLRI/tunnelctl/blob/fbb6b4e8c6ceddb64b0ea02dd91c029d3dcd0fbd/lib/services.sh#L206-L239) puts stunnel in front of loopback SSH and optionally the bridge, with a TLS 1.2 floor. The [timer](https://github.com/SSLRI/tunnelctl/blob/fbb6b4e8c6ceddb64b0ea02dd91c029d3dcd0fbd/lib/services.sh#L303-L328) drives [account enforcement](https://github.com/SSLRI/tunnelctl/blob/fbb6b4e8c6ceddb64b0ea02dd91c029d3dcd0fbd/libexec/watchdog.sh#L12-L22). Process restart comes from systemd. Neither confirms that a client can use a particular forward.

The [switching response](https://github.com/SSLRI/tunnelctl/blob/fbb6b4e8c6ceddb64b0ea02dd91c029d3dcd0fbd/libexec/ws-proxy.py#L10-L21) and [relay](https://github.com/SSLRI/tunnelctl/blob/fbb6b4e8c6ceddb64b0ea02dd91c029d3dcd0fbd/libexec/ws-proxy.py#L65-L103) implement an HTTP preface followed by raw stream copying. They do not establish the per-request acceptance value and framed binary exchange required by [RFC 6455](https://www.rfc-editor.org/rfc/rfc6455). Use a real WebSocket implementation at both ends. The [installer's SSH changes](https://github.com/SSLRI/tunnelctl/blob/fbb6b4e8c6ceddb64b0ea02dd91c029d3dcd0fbd/lib/services.sh#L106-L134) affect host administration. Our installer should leave the operator's SSH daemon, login policy and firewall untouched.

### 3. chrisdeutsch/pyautossh

The [connection attempt](https://github.com/chrisdeutsch/pyautossh/blob/3dd7bd32c84d92e0574b6b50eacf6d5f6a051d86/src/pyautossh/pyautossh.py#L34-L65) wraps the SSH executable in a subprocess context. The [outer loop](https://github.com/chrisdeutsch/pyautossh/blob/3dd7bd32c84d92e0574b6b50eacf6d5f6a051d86/src/pyautossh/pyautossh.py#L94-L107) stops on exit code zero and otherwise applies a fixed sleep with an optional attempt limit. A 30-second wait timeout cannot establish end-to-end health. [Python waits for a subprocess when its context exits](https://docs.python.org/3/library/subprocess.html#popen-objects), so this is also unsuitable as an independent periodic watchdog.

The [test file](https://github.com/chrisdeutsch/pyautossh/blob/3dd7bd32c84d92e0574b6b50eacf6d5f6a051d86/tests/test_pyautossh.py#L1-L2) has no behavioral assertion. Start with deterministic tests for stop during backoff, failure before readiness and a live but unresponsive transport.

### 4. goodboys-ai/tunneld

[Command construction](https://github.com/goodboys-ai/tunneld/blob/567803eb6581d03964899b2b84198f142bafb838/src/tunneld/command.py#L62-L132) groups multiple forwards under one shell-free SSH process, sets keepalives and requests failure on forward setup errors. [Configuration validation](https://github.com/goodboys-ai/tunneld/blob/567803eb6581d03964899b2b84198f142bafb838/src/tunneld/config.py#L249-L315) checks overlapping listeners. The [supervisor](https://github.com/goodboys-ai/tunneld/blob/567803eb6581d03964899b2b84198f142bafb838/src/tunneld/supervisor.py#L265-L293) doubles a bounded retry interval, waits interruptibly and resets after 30 seconds of stability. [Tests](https://github.com/goodboys-ai/tunneld/blob/567803eb6581d03964899b2b84198f142bafb838/tests/test_supervisor.py#L124-L158) exercise the reset.

The [running state](https://github.com/goodboys-ai/tunneld/blob/567803eb6581d03964899b2b84198f142bafb838/src/tunneld/supervisor.py#L239-L241) follows a short process check. Keep process liveness separate from route readiness. Adapt the stop sequence to async tasks, add randomized delay and avoid reliance on its [Unix socket control plane](https://github.com/goodboys-ai/tunneld/blob/567803eb6581d03964899b2b84198f142bafb838/src/tunneld/daemon.py#L269-L295) on Windows. Do not run multiple reconnect managers around the same connection.

### 5. yibaiba/hideck

The [proxy manager](https://github.com/yibaiba/hideck/blob/d10d7769a7dc9f7370fdb29c9f48b204f83930a0/internal/proxy/server/manager.go#L70-L156) reconciles instances. A [bound dialer and accounting wrapper](https://github.com/yibaiba/hideck/blob/d10d7769a7dc9f7370fdb29c9f48b204f83930a0/internal/proxy/server/server.go#L115-L171) attach outbound traffic to a selected interface and count bytes. [Layer-specific health events](https://github.com/yibaiba/hideck/blob/d10d7769a7dc9f7370fdb29c9f48b204f83930a0/internal/device/health_watchdog.go#L68-L123) preserve failure counts and a recovery window. [Profile transitions](https://github.com/yibaiba/hideck/blob/d10d7769a7dc9f7370fdb29c9f48b204f83930a0/internal/device/pool_esim_switch.go#L204-L275) identify stale operations. The [dashboard](https://github.com/yibaiba/hideck/blob/d10d7769a7dc9f7370fdb29c9f48b204f83930a0/web/src/views/Dashboard.vue#L101-L120) samples device and traffic information at different rates.

Treat a modem reset separately from a failed SSH channel. Keep proxy payload counters separate from interface totals and show unavailable readings explicitly. The [license and vendored dependencies](DEPENDENCIES.md) rule out adopting this tree for the proposed distribution.

### 6. MengMengCode/VoCat

[Device events](https://github.com/MengMengCode/VoCat/blob/a5d61ce24c6c48404881c4b6f6dc392c28fb64ac/internal/device/data.go#L157-L196), [interface validation](https://github.com/MengMengCode/VoCat/blob/a5d61ce24c6c48404881c4b6f6dc392c28fb64ac/internal/exportproxy/manager.go#L338-L350) and [paired resolver and dialer selection](https://github.com/MengMengCode/VoCat/blob/a5d61ce24c6c48404881c4b6f6dc392c28fb64ac/internal/exportproxy/manager.go#L452-L465) show why a network change affects both name lookup and new sockets. The [SOCKS handler](https://github.com/MengMengCode/VoCat/blob/a5d61ce24c6c48404881c4b6f6dc392c28fb64ac/internal/exportproxy/proxy_socks.go#L42-L63) is CONNECT-only. [Readiness](https://github.com/MengMengCode/VoCat/blob/a5d61ce24c6c48404881c4b6f6dc392c28fb64ac/internal/server/health_endpoints.go#L11-L30) tests storage, and the [dashboard](https://github.com/MengMengCode/VoCat/blob/a5d61ce24c6c48404881c4b6f6dc392c28fb64ac/web/src/pages/DashboardPage.tsx#L34-L72) polls different resources independently.

The [radio mapping](https://github.com/MengMengCode/VoCat/blob/a5d61ce24c6c48404881c4b6f6dc392c28fb64ac/internal/device/data.go#L1282-L1298) includes UTRAN, LTE and NR5G. A label cannot establish 5G data performance or device support. The [eUICC module](https://github.com/MengMengCode/VoCat/blob/a5d61ce24c6c48404881c4b6f6dc392c28fb64ac/internal/device/esim_lpa.go#L74-L145) contains device-level operations. Exclude VoCat from builds and testing under the current project plan. Its [evaluation terms](https://github.com/MengMengCode/VoCat/blob/a5d61ce24c6c48404881c4b6f6dc392c28fb64ac/LICENSE) are restrictive even though the source is visible.

### 7. Cat0513/euiccbridge

[USB topology](https://github.com/Cat0513/euiccbridge/blob/0abd4470f432b8e2426171935c4aae868bb9a3b2/euiccbridge/core/device_topology.py#L42-L75), [QMI status](https://github.com/Cat0513/euiccbridge/blob/0abd4470f432b8e2426171935c4aae868bb9a3b2/euiccbridge/core/qmi.py#L71-L98) and [tool checks](https://github.com/Cat0513/euiccbridge/blob/0abd4470f432b8e2426171935c4aae868bb9a3b2/euiccbridge/core/doctor.py#L39-L64) separate device discovery from diagnostics. [Per-device locking](https://github.com/Cat0513/euiccbridge/blob/0abd4470f432b8e2426171935c4aae868bb9a3b2/euiccbridge/core/device_lock.py#L51-L86) uses a bounded OS lock. [Profile switching](https://github.com/Cat0513/euiccbridge/blob/0abd4470f432b8e2426171935c4aae868bb9a3b2/euiccbridge/core/esim.py#L251-L285) requests confirmation and checks current inventory before making changes.

A multi-step switch can leave the device offline if the later step fails. A future adapter must lock the whole transaction, re-read actual state and surface an uncertain result without repeating a write. Keep identifiers, tool arguments and raw tool output out of telemetry. Replace the [external IP probe default](https://github.com/Cat0513/euiccbridge/blob/0abd4470f432b8e2426171935c4aae868bb9a3b2/euiccbridge/core/data.py#L89-L96) with an optional operator-owned endpoint. Review external binaries independently of the Python license.

### 8. damonto/sigmo

**Available.** GitHub returned the [pinned tree](https://github.com/damonto/sigmo/tree/21991b94dfcfdc56de55265c3c7135fe28f7d06f) and [v5.0.2](https://github.com/damonto/sigmo/releases/tag/v5.0.2) at the same commit. [Profile operations](https://github.com/damonto/sigmo/blob/21991b94dfcfdc56de55265c3c7135fe28f7d06f/internal/app/esim/operations.go#L15-L89) are separate from the [enable lifecycle](https://github.com/damonto/sigmo/blob/21991b94dfcfdc56de55265c3c7135fe28f7d06f/internal/app/esim/lifecycle.go#L150-L210). After certain transport interruptions, it invalidates the old client and checks which profile is active. Its [test suite](https://github.com/damonto/sigmo/blob/21991b94dfcfdc56de55265c3c7135fe28f7d06f/internal/app/esim/enable_recovery_test.go#L136-L210) includes coordination and eUICC replacement cases.

The [HTTP proxy](https://github.com/damonto/sigmo/blob/21991b94dfcfdc56de55265c3c7135fe28f7d06f/internal/pkg/internet/proxy_http.go#L43-L71) and [SOCKS5 association](https://github.com/damonto/sigmo/blob/21991b94dfcfdc56de55265c3c7135fe28f7d06f/internal/pkg/internet/proxy_socks5.go#L89-L155) are independent of profile control. [UDP handling](https://github.com/damonto/sigmo/blob/21991b94dfcfdc56de55265c3c7135fe28f7d06f/internal/pkg/internet/proxy_socks5.go#L212-L246) checks the source, drops fragmented messages and maintains destination-specific state. Carry these behaviors into local acceptance tests. The [binary distribution notice](https://github.com/damonto/sigmo/blob/21991b94dfcfdc56de55265c3c7135fe28f7d06f/THIRD_PARTY_NOTICES.md) requires separate attention beyond the root MIT file.

## What the evidence changes

| Question | Recommendation | Proof still needed |
|---|---|---|
| Can one running process survive a mobile handover? | Keep listeners alive, retire stale upstream connections and probe a new route. | Interrupt an owned route during an active transfer and verify a fresh request. |
| Should TLS restart on every error? | Retry transient I/O failures. Stop retries after a certificate, identity or policy failure. | Invalid certificates and keys never lead to weaker connections. |
| Does SSH carry UDP automatically? | Restrict the first UDP implementation to authorized direct routes. | UDP lifecycle and leakage tests, separate from SSH tests. |
| Does Loop require modem control? | An active OS data route is enough to attempt a tunnel. Profile access is a separate capability. | Confirm provider, plan, device and permitted use on real hardware. |
| Can upstream code be merged wholesale? | Build independent modules and evaluate narrowly selected packages. | Lock, audit and license-check exact release artifacts before distribution. |
