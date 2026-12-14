# Phase 4 · Console, devices and deployment

**14 December 2026 · 0.4.0a1 · Development build**

[Console guide](CONSOLE.md) · [Deployment](DEPLOYMENT.md) · [Verification plan](VERIFICATION.md) · [Workflow history](https://github.com/drabkb786/Esim-loop-end/actions)

## Verification scope

Local Debian 13, Python 3.12.16 and OpenSSH fixtures ran 73 tests. 72 passed. The sandbox prohibited one Linux notification socket test. That test also runs on Ubuntu in CI. The [successful deployment and browser run](https://github.com/drabkb786/Esim-loop-end/actions/runs/49217379100) used 72 tests per Linux version before the additional shared observation test. Check the workflow history for subsequent commits.

| Case | Evidence | Remaining work |
|---|---|---|
| O1 · Access | Unauthorized, incorrect origin, mismatched Host, missing request token, expired session, viewer write, oversized body, login rate limit and management destination denial | External audit and longer multi-user load |
| O2 · Settings | Preview, validate, confirm, backup, restore, injected atomic replacement failure, stale preview and manual file changes. A live session survived numeric changes. | Topology, credentials and certificate replacement require offline validation and restart. Comments are removed when saving normalized TOML. |
| O3 · Operations | Verified payload counters, one-client disconnect, isolated listener restart, stop and start with the same operator session, native SSH pool reset, bounded events, UDP forwarding, reuse of the network monitor | Longer runs, separate gateways and larger populations. Browser refresh uses polling. |
| Browser | Chrome on an Ubuntu runner, desktop 1400 px and narrow 390 px viewports. Checked login, all six operator pages, client disconnect, stop/start/restart, listener controls, config update, restore and viewer permissions. | Native mobile browsers and accessibility review on physical devices |
| O4 · Deployment | Tested Docker image build, restricted user, Compose panel and engine, forwarding to a loopback HTTP fixture, Ubuntu systemd installation and boot enablement, backup/restore, second wheel activation, rollback and removal. Windows ran 11 selected checks. | Real reboot, separate Debian systemd installation, migration across release versions and Windows service packaging |
| M1–M6 · Device checks | Synthetic ModemManager JSON and lpac response fixtures covered redaction, stale signal, IPv6 bearer, wrong card, denied permission, confirmation, readback, timeout without repeated write and same-account device lock. | All physical carrier, modem, eUICC and radio combinations remain unverified. |

The systemd test installs two distinct builds of the same source on a disposable host. It does not exercise database or schema migration. The workflow uses a private, temporary operator key. The production installation script has separate operator instructions. The two verification scripts in `deploy` are intended only for disposable CI runners.

## Transfer measurements

[Raw transfer results](research/phase4-transfer.json) · [Memory samples](research/phase4-memory.json) · [Harness](../tests/performance.py)

Eight concurrent clients each sent 512 KiB through a loopback echo path and checked the returned SHA-256. The measured 8 MiB per trial counts both directions. Each receiver yielded after every 16 KiB read. Three trials ran per case. Timing started after connections had been established. CPU time covers the Python lab process. Separate OpenSSH process CPU is excluded. The active task count includes the clients, server and test harness.

| Local path | Median aggregate MiB/s | Median CPU ms | Active tasks |
|---|---:|---:|---:|
| Direct echo | 514.85 | 15.54 | 17 |
| TCP forward, 16 KiB | 441.13 | 18.14 | 41 |
| TCP forward, 32 KiB | 468.28 | 17.08 | 41 |
| TCP forward, 64 KiB | 392.00 | 20.17 | 41 |
| Shared native SSH | 162.54 | 49.21 | 41 |

The relay retains its 32 KiB read size. The small sample favored it among the three tested sizes and individual runs varied significantly. One SSH connection served all 24 transfers. The separate accelerated idle experiment observed 10 independent echo checks in approximately one second including startup. This is 240 application bytes in each direction plus transport overhead. The ordinary default interval is 30 seconds. Recovery is opt-in. When a supervisor is present, the console reuses its network observation to avoid a second host scan.

## WSS resource investigation

A separate instrumented series interrupted SSH over WSS 120 times with an outstanding response. Every 30 cycles the harness waited 250 ms, measured traced Python allocations, requested garbage collection in the test process and measured again. No forced collection runs in the production engine.

| Completed cuts | RSS MiB | Python traced bytes after collection | Descriptors | Tasks |
|---:|---:|---:|---:|---:|
| 30 | 52.8 | 4,314,990 | 22 | 15 |
| 60 | 55.9 | 4,336,921 | 22 | 15 |
| 90 | 58.3 | 4,355,570 | 22 | 15 |
| 120 | 58.5 | 4,375,626 | 22 | 15 |

RSS increased by about 5.7 MiB between the first and last checkpoints. The Python allocation increase after collection was about 59 KiB, including retained measurements. Both ends of the tunnel and test fixtures share a process. Native allocations, allocator retention and a longer-term leak remain possible. Use separate processes and longer uninterrupted runs before making any memory stability or production capacity claim.

## Reproduce

Use an authorized, isolated Linux development host with OpenSSH server and curl on PATH. The regular suite uses the installed package. The optional browser test also needs a compatible Google Chrome executable on PATH, or set `BROWSER_BIN` to a local Chromium executable. Keep output files outside the checkout.

~~~sh
python -m pip install '.[all]'
python -m unittest discover -v
python -m pip install playwright==1.62.0
python -m unittest -v tests.browser_check
TRANSFER_RESULTS=/tmp/transfer.json MEMORY_RESULTS=/tmp/memory.json python -m tests.performance
~~~

Check for skipped tests if a local prerequisite is missing. CI currently emits upstream AsyncSSH warnings about DSA deprecation. The SSH lab generates Ed25519 keys. Review dependency compatibility again before Phase 5. No stable release or live device compatibility claim is attached to this build.
