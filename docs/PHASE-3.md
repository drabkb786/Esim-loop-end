# Phase 3 · Connection recovery test record

**14 December 2026 · 0.3.0a1 · Local Linux fixtures**

[Recovery guide](RECOVERY.md) · [Raw measurements](research/recovery-trials.json) · [Test plan](VERIFICATION.md) · [Core tests](PHASE-2.md)

## What was verified

The installed wheel ran 58 tests on Debian 13 with Python 3.12.16. **57 passed, one was skipped, and none failed.** The sandbox denied creation of a Unix datagram socket. The notification encoding and permission-error test passed. The Linux CI workflow also runs the real notification socket test on hosts that permit it. A local notification receiver does not establish a complete systemd installation.

The engine used h11 0.16.0, psutil 7.2.2, AsyncSSH 2.24.2, websockets 17.4, cryptography 50.0.0 and Python's OpenSSL 3.5.9. Independent tools were OpenSSH 10.0p2 and curl 8.14.1. The offline wheel was installed in a separate directory. The optional AsyncSSH and websockets modules came from verified upstream tag sources outside the checkout. CI installs the published dependencies separately.

| Case | Evidence | Scope or limitation |
|---|---|---|
| R1 · Lost connections | Interrupted TCP, TLS, native SSH, SSH over TLS and SSH over WSS. Each numbered upload was observed exactly once. Broken streams closed and a fresh request succeeded. | The client had an outstanding reply at the cut. No guarantee of transaction outcome at the origin. |
| R2 · Live port, no service | A silent echo server changed readiness while the engine stayed live. A denied HTTP check blocked the route. | A connection-only probe cannot detect an application that accepts connections and never responds. |
| R3 · Network change | Injected address and offline samples exercised the automatic monitor, paused retries, discarded a stale success and forced fresh resolution. A network event invalidated a live UDP mapping. A controlled clock checked six attempts per rolling minute over ten minutes. | The resolver failure and network changes were injected. No physical suspend, carrier transition, system DNS edit or external ping. |
| R4 · Failover | Directed requests to an approved backup, preserved existing backup sessions on return, refused new work when all endpoints failed and enforced cooldown after a network event. | SSH paths used two separately controlled links to one local OpenSSH daemon. Independent remote sites require field tests. |
| R5 · Trust | Wrong certificate, wrong host key and wrong SSH user key blocked recovery without trying the backup. A corrected TLS endpoint worked on explicit restart. A transport downgrade was rejected during configuration. | Valid certificate rotation used two leaf certificates under the same lab CA. |
| R6 · Process | Cancellation during a check and backoff, shutdown under load, duplicate instance rejection, worker kill and forced event-loop stall, worker replacement and port reuse. | The crash and stall tests used Linux signals. Windows CI covers a smaller set of lifecycle and network tests. |

## Timed interruption series

The [repeatable harness](../tests/recovery_trials.py) ran **30 trials per fault, 270 total**. Each trial opened a client stream, sent a unique record and withheld its reply at the controlled origin. The harness then triggered the fault, observed backoff, restored the local path, waited for readiness and verified an echo through a fresh client. The original record count had to remain one. EOF was required for cut transports. The silent, delayed and DNS cases can leave an existing stream intact.

Times below are milliseconds **from restoration to a verified fresh response**. They exclude detection and the outage itself. The JSON records detection, restoration, readiness and fresh completion relative to fault injection. Median is the midpoint of the sorted central pair and p95 is the 29th ordered result out of 30. Observations use a 10 ms polling interval.

| Injected fault | Passed | Failed | Median ms | p95 ms | Maximum ms |
|---|---:|---:|---:|---:|---:|
| TCP origin cut | 30 | 0 | 144.481 | 198.679 | 201.361 |
| TLS origin cut | 30 | 0 | 151.046 | 198.321 | 199.323 |
| Trusted TLS certificate rotation | 30 | 0 | 156.404 | 197.305 | 210.570 |
| One-way reply loss | 30 | 0 | 144.294 | 199.918 | 205.565 |
| Delayed responses | 30 | 0 | 152.445 | 196.121 | 197.281 |
| DNS failure | 30 | 0 | 146.251 | 206.242 | 206.771 |
| Native SSH cut | 30 | 0 | 208.051 | 262.032 | 526.177 |
| SSH over mutual TLS cut | 30 | 0 | 262.321 | 294.094 | 301.859 |
| SSH over WSS cut | 30 | 0 | 265.180 | 314.167 | 326.099 |

The lab used one missed check, a 100 ms interval, 150 ms direct probe deadline or 2 s SSH deadline, a 100–200 ms range of retry ceilings, 20 recovery attempts per second and 300 ms stability reset. Delay injection held responses for 400 ms. The DNS case raised a temporary resolver error inside the test process. SSH tests cut the outer socket between the client and a local service. The retry budget and cooldown tests are separate from the timing series. Default production-style settings are considerably slower. These numbers do not predict recovery time on a mobile network.

### Resource observations

The raw report samples the whole Python lab process, including the gateway, controlled servers and client fixtures. It records RSS in bytes, descriptors and live asyncio tasks before the first fault, 250 ms after the last trial and after the engine has drained its client sessions and retired pools. Descriptor and task counts returned to their starting values in every case. In both direct TLS cases, three additional descriptors and tasks were visible during the drain window and released before the last snapshot.

### Additional WSS stress test

An initial attempt to drive 150 rapid SSH-over-WSS interruptions timed out with the test gateway's default admission budget of 120 incoming connections per minute. We raised the ceiling to 1,000 per minute in the isolated trial fixtures only, matching the test client's existing ceiling. The runtime default remains 120. The nine-case series above uses these same fixture limits.

A [separate run of 150 WSS interruptions](research/wss-endurance.json) passed all 150 checks. The p95 from restored link to fresh response was 297.474 ms. RSS was 42.2 MiB before the run, 49.3 MiB after 30 interruptions and 56.7 MiB after draining at 150. After draining, the process again had 22 descriptors and 15 tasks. The RSS increase merits a longer soak with separate client and gateway processes. These measurements cannot establish the cause of the increase or exclude memory leaks.

## Reproduce the checks

Use an isolated Linux test host with Python 3.11 or later, curl, OpenSSH server on PATH and permission to open local TCP and UDP sockets. The OpenSSH fixture generates its own keys and uses a temporary configuration. The repeated series requires the OpenSSH fixture to actually run. Check for skipped tests and confirm a new results file was written.

~~~sh
python -m pip install '.[all]'
python -m pip check
python -m unittest discover -v
TRIALS=30 RESULTS=/tmp/esim-loop-end-local-results.json python -m tests.recovery_trials
TRIAL_CASE=ssh_wss TRIALS=150 RESULTS=/tmp/esim-loop-end-wss.json python -m tests.recovery_trials
~~~

The harness aborts on assertion failure and writes a complete report only after every case passes. The SHA-256 in the report covers concatenated bytes of sorted Python files in `src/esim_loop_end` followed by sorted Python files in `tests`. Keep local results separate from the published record.

We also ran the installed CLI with two loopback HTTP servers. A real curl request reached the primary, the backup during the outage and the primary again after cooldown and two successful checks. The [sample configuration](../examples/recovery.toml) and [operator guide](RECOVERY.md) provide a separate HTTP failover exercise with real timers.

## Remaining field work

No real Loop subscription, physical SIM, modem, radio handover or external gateway was used. Full systemd deployment, Windows service recovery, Docker lifecycle, field data costs and sustained-load behavior need separate validation. The device and release gates in the [verification plan](VERIFICATION.md) remain open.
