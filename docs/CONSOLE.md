# Local management console

[Overview](../README.md) · [Deployment](DEPLOYMENT.md) · [Recovery](RECOVERY.md) · [Validation](PHASE-5.md)

The console is optional. It serves a local page and the data engine in the same process. Start it with a dedicated configuration, an operator key and, if needed, a separate read-only viewer key. Stop any other owner of that configuration first.

## Start on Linux

Use an activated Python 3.11+ virtual environment in the checkout. The following creates a private working copy on first use. The sample forwards to an HTTP service you control on local port 18000. See the [local forwarding exercise](../README.md#start-a-local-forward).

~~~sh
python -m pip install --require-hashes --only-binary=:all: -r requirements.txt
python -m pip install --no-deps '.[all]'
python -m pip check
umask 077
mkdir -p local
test -e local/config.toml || cp examples/local.toml local/config.toml
read -rs -p 'Operator key ' ESIM_OPERATOR_KEY
printf '\n'
export ESIM_OPERATOR_KEY
esim-loop-end check local/config.toml
esim-loop-end panel local/config.toml
~~~

Open **http://127.0.0.1:8790/** and sign in with that key. Choose a randomly generated secret of at least 24 and at most 256 printable ASCII characters. A password manager can generate and store it. For the optional viewer set `ESIM_VIEWER_KEY` in the same way before startup. Never reuse proxy or SSH credentials. Clear the shell variables with `unset ESIM_OPERATOR_KEY ESIM_VIEWER_KEY` when finished. The `panel` extra alone is enough for direct routes. The `all` extra also installs SSH and WebSocket support.

The URL must use the exact address and port. To change the port pass `--port 8890` and update the browser URL. The console rejects mismatched Host and Origin headers, requests with query strings and cross-origin actions. It uses a random session token and a separate request token, kept in tab session storage. Sessions expire after 30 minutes. Eight invalid logins in a rolling minute block further attempts until the budget recovers. Sign out before leaving the device. Only run it on a trusted host and browser. A different process taking over the same local origin could read browser storage.

## Operate the engine

| View | Information and controls |
|---|---|
| Overview | Engine uptime, active clients, directional payload totals and rates, process CPU and RSS, host connectivity and upstream check counts. Stop, start or restart the data engine while keeping the console available. |
| Routes | Inspect listener binds, TLS policy, availability, latency, errors, SSH pools and recovery groups. Stop or restart a single listener. Reset a primary SSH route to end its sessions and refresh its connection. Shared members of that SSH route are affected together. |
| Clients | Disconnect one active stream or fixed UDP mapping by ephemeral ID. A SOCKS5 UDP association follows its TCP control session. |
| Cellular | Observe host network changes and the optional local modem reader. Missing, stale and zero values are shown separately. |
| Events | Read the last 128 management and connection events plus recent transitions from the current recovery groups. Entries use listener and route labels. Keep these labels non-sensitive. |
| Settings | Operator-only preview, apply, backup and restore for the connection and recovery values. |

The browser refreshes about every two seconds and retries after a failed poll. Missed polls may miss old events once a buffer wraps. Rates cover about two minutes, calculated from measured payload changes. Totals restart with the data engine. Health latency includes the configured probe. A listener can be open while its upstream remains unavailable. Unsupervised listeners have no latency evidence. A configured TLS policy alone does not prove a successful handshake. See [health checks](RECOVERY.md).

Changes require confirmation. A stopped listener releases its port. A shared monitor remains active until its last listener stops. A route reset preserves its retry budget and leaves blocked routes blocked. Stopping a listener or disconnecting a client may interrupt a transfer. An intentional engine stop lasts for the current console process. Restarting the console starts all configured listeners again. To keep them offline across boots stop or disable the process owner.

## Settings and rollback

The panel never sends the original TOML, secret references, account names, private keys or server addresses to the settings form. It accepts only numeric `limits` and `recovery` fields. Review a generated preview before confirming. Numeric changes take effect on future operations. Existing sessions, already scheduled timers and open connections can keep their old deadlines. The current configuration revision must still match. An external file edit blocks writes until the file is reconciled and the console is restarted.

Every apply validates first, saves the prior revision and atomically replaces the TOML in its own directory. The resulting file is normalized and does not retain comments. Backups contain the validated configuration including file paths, labels and environment variable names. The last 20 are stored locally in `config.toml.backups`. Keep this directory private. Back up the referenced key files, CA material and environment separately in secure storage. Restoring an older revision assigns a new revision number. Route, address, credential and trust changes require the offline workflow. Stop the owner first.

~~~sh
esim-loop-end backup local/config.toml
esim-loop-end restore local/config.toml --backup-id "$BACKUP_ID"
esim-loop-end check local/config.toml
~~~

Set `BACKUP_ID` to the identifier printed by the first command for the desired backup. The CLI requires a parseable active configuration. For an unreadable file, move it aside, copy a trusted backup to the original location with private permissions and validate before starting.

## Cellular diagnostics

On a supported Linux device run `mmcli -L` locally to find a modem you control. Do not share its raw output. Start with `esim-loop-end panel local/config.toml --modem 0`, replacing 0 with its actual index. Without this switch the modem reader is disabled. With it the reader requests JSON from [ModemManager](https://manpages.debian.org/testing/modemmanager/mmcli.1.en.html) every 30 seconds plus query time. It reads the selected device and up to eight associated bearers, keeps only allowlisted status fields, and reports unavailable data when permissions or hardware are missing. The index can change after a reconnect. Recheck the selection after hardware replacement. A VPS sees its own interfaces. Phone tethering alone provides no evidence of the active SIM or radio technology.

## Optional eUICC adapter

The Linux terminal command uses an independently installed [lpac](https://github.com/estkme-group/lpac/blob/main/docs/USAGE.md) with one explicitly configured local reader. It is outside the web console and service. Use only an authorized, compatible eUICC and profile. Verify the reader selection with the hardware provider. Disconnect unrelated readers and stop competing profile managers before use.

1. Run `esim-loop-end profiles`. Each line has an opaque selection token, the last four digits and the profile state. Raw card identifiers stay inside local device processing.
2. Before switching, ensure local physical access, an independent offline way to restore the prior profile and permission from the provider. A switch can immediately interrupt mobile service.
3. Run `esim-loop-end profiles --switch "$PROFILE_TOKEN"` with the token of the chosen disabled profile. Confirm the displayed suffix and type the exact local authorization phrase. The adapter rechecks the device and inventory, makes one enable call by application identifier and reads back the result.
4. If the result is unknown, inspect the device with the approved offline management tool before considering another operation. Verify network service separately. Never automate retries of a profile write.

The lock coordinates commands under the same operating-system account. It cannot prevent competing external software or a physical swap during the device call. The adapter has no download, deletion or automatic failover operation. The device tests use fixtures. No carrier or specific hardware support has been certified.
