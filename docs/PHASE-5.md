# Release candidate verification

**Esim Loop End 0.5.0rc1 · 14 December 2026**

[Release notes](../CHANGELOG.md) · [Installation and rollback](DEPLOYMENT.md) · [Compatibility plan](VERIFICATION.md) · [CI run](https://github.com/drabkb786/Esim-loop-end/actions/runs/49296419447)

This candidate is ready for evaluation on authorized systems. Production sign-off remains open. Tests used loopback services, generated certificates, isolated OpenSSH servers and simulated network failures. No mobile account or external gateway was used for traffic tests.

## What passed

The [engine and test sources](https://github.com/drabkb786/Esim-loop-end/tree/2725bec0b5078a7a22c9f298ba2e3a069121d8f1) produced the measurements below. The same suite runs on every candidate build. Use the [workflow history](https://github.com/drabkb786/Esim-loop-end/actions/workflows/phase2.yml) to check the release commit and its distribution job.

| Environment | Result | Scope |
|---|---|---|
| Ubuntu 24.04, Python 3.11, 3.12 and 3.13 | 79 of 79 passed on each version | Core, proxy, TLS, SSH, WS, WSS, recovery, UDP, console API and device fixtures |
| Ubuntu, clean Python 3.12 virtual environment | 79 of 79 passed, plus mixed traffic smoke test | Rebuilt wheel compared byte for byte with the wheel from the checkout. Installed the distribution with the hashed runtime lock. |
| Windows runner, Python 3.12 | 11 of 11 passed | Selected listener, lock, network, recovery, cancellation and console checks |
| Chrome on Linux | Passed at 1400 and 390 pixel widths | Desktop and narrow viewports, login, actual client disconnect, navigation and controls |
| Docker Compose and Ubuntu systemd | Passed | Engine and console, installation, startup enablement, upgrade, backup, restore, rollback and removal |
| Debian 13 lab, Python 3.12.16 and 3.13.5 | 78 passed, one skipped | Local socket restrictions prevented the Unix datagram notification test. The same test passed on Ubuntu. |

See the [per-protocol coverage](PHASE-2.md), [recovery behavior](PHASE-3.md) and [console and hardware scope](PHASE-4.md). Tests cover SOCKS4 IPv4 CONNECT, SOCKS5 authentication and direct UDP association, HTTP/1.1 absolute-form requests, CONNECT, TLS 1.2 and 1.3, SSH key verification, shared channels, and loopback TCP and UDP. Plain WebSockets are restricted to loopback. An interrupted stream ends and the application must open a fresh connection.

### Cancellation during connection setup

A deterministic loopback test reproduced an accepted socket and handshake slot remaining open when a task was cancelled before the session coroutine started. The fix closes the socket and returns the slot in the task completion callback. The [regression test](../tests/test_core.py) immediately opens another connection with a one-slot limit, verifies the echo and checks shutdown. A separate stress run on each local Python version cancelled 1,000 consecutive connections and verified a fresh echo before and after. Each process returned to nine descriptors and one task.

An [earlier Python 3.13 run](https://github.com/drabkb786/Esim-loop-end/actions/runs/49293799645/job/151667792519) timed out during recovery testing. A local loop reproduced a shutdown hang on round 23. Task traces showed an open data stream while server shutdown waited on its clients. A second regression test reproduced the cleanup race on Python 3.12 and 3.13. Cancellation could arrive after scheduling socket cleanup but before either close call ran. Both streams now start closing before any wait. Both regression tests passed. Two follow-up runs on Python 3.13.5 repeated the backoff and reset tests for 25 and 50 rounds respectively. All 150 test executions passed after the change. Shutdown in the reset test now has explicit deadlines.

## Recovery under injected faults

[Raw observations](research/phase5-faults.json) · [Harness](../tests/recovery_trials.py)

All 270 trials passed. Durations below are milliseconds from removing the fault to the first successful fresh echo. Detection time before restoration is recorded separately in the samples. Each trial checked that the origin received its numbered upload exactly once. The test uses accelerated health and retry intervals. A real outage can outlast the retry window.

| Fault | Passed | Median ms | p95 ms | Max ms |
|---|---|---:|---:|---:|
| TCP origin restart | 30/30 | 151.6 | 199.0 | 206.8 |
| TLS origin restart | 30/30 | 144.7 | 204.9 | 213.9 |
| Trusted certificate rotation | 30/30 | 157.0 | 202.6 | 212.7 |
| Silent application | 30/30 | 141.7 | 198.5 | 200.0 |
| Delayed replies | 30/30 | 137.4 | 188.4 | 194.7 |
| Simulated DNS failure | 30/30 | 168.0 | 190.0 | 200.1 |
| Native SSH interruption | 30/30 | 222.4 | 249.5 | 269.8 |
| SSH over TLS interruption | 30/30 | 285.8 | 350.3 | 379.3 |
| SSH over WSS interruption | 30/30 | 259.2 | 304.9 | 311.3 |

### SSH over WSS endurance

[Separate gateway process readings](research/phase5-wss.json) · [Harness](../tests/endurance.py)

All 1,000 forced disconnects recovered in a 298.02-second run. Fresh requests completed a median 270.9 ms after restoration, with p95 of 331.0 ms and a maximum of 789.2 ms. All 1,000 origin records were unique. No client sessions or fault injector connections remained after shutdown.

| Metric | Cycle 1 | Cycle 650 | Cycle 1,000 |
|---|---:|---:|---:|
| Client and local fixtures, RSS MiB | 42.31 | 63.28 | 63.32 |
| Gateway process, RSS MiB | 24.37 | 30.63 | 32.29 |
| Client descriptors / tasks | 20 / 11 | 20 / 11 | 20 / 11 |
| Gateway descriptors | 10 | 10 | 10 |

Client RSS changed from 63.28 MiB at cycle 650 to 63.32 MiB at cycle 1,000. The client process also retains fixture records. A [120-cycle memory diagnostic](research/phase5-memory.json) ran both sides in one process. After explicit garbage collection at each sample, Python-traced allocations changed from 4,336,046 bytes at cycle 30 to 4,389,044 at cycle 120. The separate 1,000-cycle run used normal garbage collection. RSS includes native allocations and allocator retention. These short tests cannot rule out longer-term memory growth. Monitor both processes in the longer soak.

## Concurrency and mixed traffic

[Load samples](research/phase5-load.json) · [Mixed traffic samples](research/phase5-mixed.json)

The Linux lab used CPU affinity to two logical processors and a 1 GiB virtual address limit per process. Other jobs shared the host. This differs from a dedicated 2-vCPU, 1 GiB VM. Clients, engine and echo services shared one Python process. The external SSH daemon was separate. The bench used Python 3.12.16, AsyncSSH 2.24.2, websockets 17.4 and cryptography 50.0.0. The CI distribution uses cryptography 51.0.1. Repeat performance measurements on the exact target runtime before sizing a deployment.

At 1, 32 and 128 sessions each client uploaded four 64 KiB blocks and verified each echo by SHA-256. All three engine cases refused an extra client at capacity. The direct echo provided the baseline. At 128 clients, descriptors and task counts returned to their pre-batch levels, including the existing pooled SSH connection. Throughput counts both directions. Memory values are samples of the combined test process.

| 128 clients | MiB/s | Echo p95 ms | CPU ms | Loaded RSS MiB | Descriptors before / drained |
|---|---:|---:|---:|---:|---:|
| Direct echo | 360.64 | 66.2 | 177.44 | 55.0 | 10 / 10 |
| TCP | 201.92 | 106.1 | 316.79 | 64.9 | 12 / 12 |
| TLS | 152.31 | 165.2 | 420.17 | 171.3 | 13 / 13 |
| SSH | 87.76 | 248.6 | 621.17 | 116.7 | 14 / 14 |

The 180-second mixed run exercised persistent and short TCP, TLS and SSH connections. It completed 119 rounds with 360 sessions and 11,698,176 verified bytes in each direction. The test kept one authenticated SSH connection. Open descriptors returned to 11 and tasks to one. The 119 short TLS connections reached the configured drain deadline after the echo. A separate regression test verified delivery of a late reply before the deadline.

## Audit and release controls

- **Trust and access.** Verified denial paths for a wrong SSH identity, missing credentials, incorrect TLS names, expiry, unknown trust roots and a missing gateway client certificate. TLS uses strict certificate checks and ignores the ambient key logging variable. Public proxy binds stay disabled.
- **Resource cleanup.** A dedicated SSH health channel preserves client capacity. Inactive UDP associations release their control socket and port. The dashboard distinguishes drain deadlines from transport failures.
- **Code and dependencies.** Ruff 0.17.7 and mypy 1.19.1 passed on the configured rules. Mypy checks untyped function bodies and allows missing third-party stubs. Gitleaks 8.30.1 reported no matches in the scanned history. pip-audit 2.10.1 reported no known vulnerabilities in the 17 pinned runtime packages at scan time. These results do not cover OS or browser packages.
- **Static security review.** [Bandit 1.9.4](https://github.com/drabkb786/Esim-loop-end/actions/runs/49296419447/job/151676914770) reported zero high, zero medium and nine low findings after installer hardening. Four B404 results flag subprocess imports and five B603 results flag process calls. Reviewed the installer, Linux device helpers, Windows route query and watchdog. They use argument lists without a shell. The installer now constrains PATH and runs Python and pip in isolated mode. The device adapter still relies on the operator's trusted PATH and the Windows monitor relies on SYSTEMROOT. Keep these environment settings and executable directories under trusted control. CI lists all findings and fails on scan errors or a severity above low.
- **Packaging.** CI checks the source archive, wheel contents, console assets, license metadata, runtime CycloneDX inventory and SHA-256 checksums. The build compares two wheels with the same source timestamp and toolchain. Verify the [installation instructions](DEPLOYMENT.md) and keep the previous release and configuration for rollback.
- **Licensing.** The owner chose [all rights reserved](../LICENSE). The Python package declares `LicenseRef-Proprietary`. Third-party packages have [separate terms](../THIRD_PARTY_NOTICES.md).
- **Upstream warning.** AsyncSSH imports a deprecated DSA interface with cryptography 51. The project rejects DSA identities and excludes DSA from trusted keys. The SSH lab uses Ed25519. Recheck compatibility before updating these dependencies.

## Reproduce the lab

Use an authorized Linux test host with bash, OpenSSH server and curl available on PATH. From a clean checkout, install the locked runtime in an isolated environment as described in [the README](../README.md#development-and-verification). Run each test independently for less interference. Replace CPU indices with two allowed CPUs on the host. Confirm every command produced a report and check for skipped tests.

~~~sh
out=$(mktemp -d)
MEMORY_RESULTS="$out/memory.json" python -m unittest tests.performance.Memory
RESULTS="$out/faults.json" TRIALS=30 python -m tests.recovery_trials
RESULTS="$out/wss.json" CYCLES=1000 python -m tests.endurance
RESULTS="$out/load.json" taskset -c 0,1 prlimit --as=1073741824 -- python -m tests.load_lab
RESULTS="$out/mixed.json" SOAK_SECONDS=180 taskset -c 0,1 prlimit --as=1073741824 -- python -m tests.soak
~~~

For the full eight-hour run, set `SOAK_SECONDS=28800`. Keep the host awake and isolated. Review task counts, drift, errors, application integrity and resource use over the entire run. Retain only redacted evidence.

## Remaining evidence before stable promotion

1. Complete the eight-hour mixed workload and investigate the gateway memory trend on the target host with the exact release lock. Repeat the load tests on the proposed constrained VM.
2. Verify authorized remote gateway failover and long mobile outages. Test an active Loop subscription and a physical SIM with documented equipment, radio generation and account permissions. Follow the [device checklist](VERIFICATION.md). Modem and eUICC tests so far used fixtures. No real profile was modified.
3. Validate reboot and upgrade behavior on the actual supported distributions, including a clean Debian systemd installation. Retest any Windows transports before advertising support beyond the recorded subset.
4. Repeat the scans on the final supported dependency set. Promote only verified combinations and retain the distribution hashes and deployment rollback record.
