# Automatic recovery

[Setup](SETUP.md) · [Example](../examples/recovery.toml) · [Measured trials](PHASE-3.md)

Supervision is opt-in. The engine maintains an available route for **new** client requests. It cannot reconstruct the state of an interrupted TCP, TLS or SSH stream. The client may receive EOF or an error and must decide whether repeating an operation is safe. The engine never buffers a failed request for replay.

## Exercise a failover locally

Install the package using the [setup guide](SETUP.md). Use a separate terminal for each of these two commands on Linux. Each serves an empty temporary directory on loopback.

~~~sh
python3 -m http.server 18000 --bind 127.0.0.1 --directory "$(mktemp -d)"
~~~

~~~sh
python3 -m http.server 18001 --bind 127.0.0.1 --directory "$(mktemp -d)"
~~~

Make sure port 18080 is free. In a third terminal in the checkout, validate the example, check the primary once and start the supervised worker.

~~~sh
esim-loop-end check examples/recovery.toml
esim-loop-end probe examples/recovery.toml --listener local-web
esim-loop-end watch examples/recovery.toml
~~~

1. Wait for `state=ready endpoint=0` in the logs. Run `curl --noproxy '*' http://127.0.0.1:18080/` from another terminal. Confirm a GET at the first server.
2. Stop only the first HTTP server. Expect a period of unavailability while missed checks and the retry threshold accumulate. Wait for `state=ready endpoint=1`, repeat the curl command and confirm the GET at the second server.
3. Restart the first server. After the cooldown and consecutive successful primary checks, new requests use endpoint 0. The example has a 60-second cooldown and checks 10 seconds apart. Any healthy pre-existing backup stream may finish there.
4. Stop the watchdog with Ctrl+C, then stop both servers. Remove the empty temporary directories when finished. Health checks generate HEAD entries in their logs.

The sample uses shorter checks than the defaults below. Choose an interval that fits your data and power budget. Health traffic can incur mobile data charges.

## Choose what to monitor

Set `recover = true` inside a supported `[[listeners]]` table. No background connection is created for a listener with recovery disabled.

| Listener | Authorized check | Optional backups |
|---|---|---|
| Direct `tcp` or `tls` | Its fixed `target` | `backup_targets` contains up to eight exact host and port strings. Each entry explicitly authorizes that service for both probes and traffic. |
| `tcp` with an SSH route | Its fixed target reached through the route | `backup_routes` lists named SSH routes in priority order. |
| `http`, `https`, `socks4` or `socks5` with an SSH route | Set `health_target` to a service already present in `allow` | Use the same SSH backup mechanism. One successful check cannot prove every destination is healthy. |

UDP, direct dynamic proxies and gateway listeners have no active route checks. An enabled network monitor invalidates UDP mappings and queued packets when it reports a change. Fresh datagrams create new mappings. SSH-only routes cannot send direct UDP.

Each SSH route has its own approved identity and pinned host key. Define backup routes in the same file, using the same transport mode as the primary. The client never falls back to direct egress. A backup is exclusive to one route group. Listeners sharing a primary must agree on recovery, health target, health check and backup order. They share one supervisor and one active SSH pool. One additional probe channel may be opened beyond the configured client channel quota. Allow for it at the server.

A direct TLS backup uses the listener's existing trust store and client credentials. Verification uses the actual selected host. Choose endpoints with the same service semantics and compatible identities. HTTP Host headers and client payloads are forwarded unchanged by a fixed forward. The engine does not rewrite them for a backup.

### Probe choices

Each check uses a dedicated connection or SSH channel. Use only targets you own or have permission to check.

| `health_check` | Traffic and success criterion |
|---|---|
| `"connect"` (default) | Complete a transport connection, including configured TLS or SSH checks. No application bytes. A silent application can pass this check. |
| `"http"` | Send `HEAD /` with a Host header, expect a 2xx response, follow no redirects and send no credentials. Use an HTTP service that permits this operation. TLS applies on an outbound `tls` forward. A client-facing `https` listener alone does not add TLS at the destination. |
| `"echo"` | Send 24 random bytes to an authorized binary echo service and verify the reply. Never use it on an arbitrary application port. |

A separate CLI `probe` checks the configured primary once. The supervised worker measures its current route independently. Neither adds heartbeat bytes to client streams.

## Timing and state

The following fields belong to the global `[recovery]` table. Durations are in seconds. All thresholds are positive. Attempt and failure counters are separate from the client admission limit under `[limits]`.

| Option | Default | Meaning |
|---|---:|---|
| `interval` | 30 | Delay after each normal check before the next one |
| `timeout` | 5 | Deadline for establishing the route and completing one probe |
| `misses` | 3 | Consecutive failed periodic checks before recovery. The first miss suspends new admissions. |
| `base_delay`, `max_delay` | 1, 60 | First and maximum retry ceilings. Double after each failure and sample uniformly from half to all of the ceiling. |
| `stable_after` | 60 | Reset the backoff counter after this much verified stable time |
| `attempts`, `window` | 6, 60 | Maximum startup, recovery, backup and failback attempts per group in a rolling window |
| `fail_after` | 2 | Transient failures on one service before advancing to the next approved candidate |
| `cooldown` | 60 | Minimum delay before checking the primary again after switching away or failing a return check |
| `failback_successes` | 2 | Consecutive passing primary checks before switching back from a healthy backup |
| `poll_interval`, `debounce` | 5, 2 | Host network polling interval and minimum time a changed sample must persist |
| `watchdog_timeout` | 30 | Maximum worker silence for the built-in watchdog, minimum 2 |
| `restart_limit`, `restart_window` | 5, 120 | Process restarts allowed within a rolling window before the parent exits with an error |

The startup check must succeed before the route serves traffic. A failed initial check enters backoff immediately. A lost SSH connection or failed direct connection setup can also trigger immediate recovery. Normal heartbeat checks and client sockets are outside the recovery attempt budget. An explicit network change cancels an outdated check and can wake a sleeping group. The rolling budget remains in force. Recovery delays can exceed the retry ceiling when the budget is exhausted or primary cooldown is active.

- `connecting` and `checking` establish the selected route. `ready` means the configured check passed. `degraded` suspends new traffic after a missed check.
- `waiting` pauses retries while the host reports no usable network. `backoff` waits for a retry. `blocked` stops automatic attempts for certificate, host-key, authentication and other recognized policy failures. Check the redacted reason, correct the relevant trust or configuration, validate it and explicitly restart. Never turn off verification to restore availability.
- `draining` and `stopped` describe shutdown. Stopping cancels an in-progress check and retry timers. The engine allows active sessions the configured drain window.

## Monitoring and process ownership

The network monitor uses local interface state, address changes and available default-route and resolver information. It runs only while at least one group is supervised. Linux uses psutil with a read-only procfs fallback for restricted environments. Windows uses psutil, route output and available DNS settings. The monitor hashes local values in memory, makes no public IP request and treats a long polling gap as a possible resume. A purely loopback group ignores external network changes. An address can exist without usable Internet service. The selected probe remains the availability check.

Embedded callers can inspect `Engine.status()` for worker liveness, aggregate readiness of supervised groups and up to 128 transitions per group. Shared SSH groups appear under their first listener name. Endpoint 0 is the primary. The check time is measured in milliseconds. A running engine with no supervised groups has no upstream evidence. Use non-sensitive listener names because they appear in logs and status. The run and watch commands start no dashboard. Use [the panel command](CONSOLE.md) to opt in.

- `run` executes one worker. On Linux it can send readiness, watchdog and shutdown messages to a supplied notification socket. Readiness at this level means the worker has started its listeners. Route outages appear in the status while the process heartbeat continues.
- `watch` runs a parent and one worker. It monitors event-loop pulses and restarts after a crash or stall with exponential delays and an independent rolling restart limit. Invalid configuration, lock conflicts and intentional clean stops end supervision. Use a single process supervisor. For an external service manager, supervise `run` directly.
- Keep the configuration directory writable only by its owner. Both the parent and worker use OS locks next to the config. Do not delete lock files while a process owns them. To change settings, stop the owner, validate the replacement and start it again.

These checks cannot identify a SIM, determine radio generation, prove carrier compatibility or manage profiles. See the [field validation plan](VERIFICATION.md).
