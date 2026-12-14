# Deployment and rollback

[Setup](SETUP.md) · [Local console](CONSOLE.md) · [Release verification](PHASE-5.md)

Use a trusted checkout and a private configuration directory. The examples bind loopback and assume a local service on port 18000. Configure only approved destinations. Test a fresh request through the installed listener before relying on any path. Use this release candidate in an isolated evaluation environment. Review the [remaining release checks](VERIFICATION.md) before deployment.

## Verify a release bundle

Use an authorized copy from the repository owner. Verify the tag and the workflow run through a trusted account. The `SHA256SUMS` file detects changes only when you trust its origin. The bundle has no independent signature. Download all eight files into a new directory and run these commands there on Linux.

~~~sh
sha256sum --check --strict SHA256SUMS
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --require-hashes --only-binary=:all: -r requirements.txt
python -m pip install --no-deps --no-index esim_loop_end-0.5.0rc1-py3-none-any.whl
python -m pip check
tar xzf esim_loop_end-0.5.0rc1.tar.gz
cd esim_loop_end-0.5.0rc1
esim-loop-end check examples/local.toml
~~~

Stop on any error. The archive includes the matching installer, unit, lock, tests, configuration examples and guides. The wheel contains the Python package, console assets and license notices. `runtime.cdx.json` covers the 17 locked Python runtime distributions. OS packages, build tools, the browser, optional device commands and the base container are outside this inventory.

The lock targets CPython 3.11–3.13 on Linux with compatible manylinux wheels and Windows x64. CI exercises Linux x64 and a Windows 3.12 subset. Other CPUs and platforms require verification. Do not remove hash checks to make an unsupported wheel install.

## Debian, Ubuntu and Linux VPS

The installer targets a systemd host with Python 3.11 or later. Use Debian 12 or later or Ubuntu 24.04 or later with the distribution Python. It runs as root for account, package and service installation. The service runs as the dedicated `esimloop` account. Inspect [the installer](../deploy/install.py) and [unit](../deploy/esim-loop-end.service) first. Do not reuse an existing unrelated service account, unit or directory.

Build a wheel on a trusted build machine. Use a clean output directory. Record the SHA-256 there and transfer that value through a trusted channel. When building and installing locally the digest checks for accidental changes between steps. A digest computed from an untrusted download provides no provenance.

~~~sh
python3 -m venv .build
.build/bin/python -m pip wheel . --no-deps -w dist
wheel=dist/esim_loop_end-0.5.0rc1-py3-none-any.whl
digest=$(sha256sum "$wheel" | cut -d ' ' -f1)
python3 deploy/install.py install --wheel "$wheel" --sha256 "$digest" --dry-run
sudo /usr/bin/python3 -I deploy/install.py install --wheel "$wheel" --sha256 "$digest" --panel --start
sudo systemctl status esim-loop-end
~~~

Install the OS package `python3-venv` first if the build machine cannot create a virtual environment. The installer may use apt for missing venv support. Keep `requirements.txt` in the trusted source root beside the `deploy` directory. The installer verifies each runtime wheel against that file and installs the project wheel with package indexes disabled. It installs the wheel and declared extras in a separate virtual environment per digest, checks dependencies and validates the configuration under the service account. Network access to the distribution and Python package repositories may be needed. The dry run checks platform and wheel inputs without making changes. It does not test port availability or contact the service manager.

- On a new installation `--panel` selects the console. Omit that switch to start only the engine. `--start` enables startup at boot and starts the service now. Without it a new installation remains stopped. An already running installation restarts when upgraded.
- `/var/lib/esim-loop-end/config.toml` holds the active configuration. The first install uses the loopback-only example. Keep this directory private to `esimloop`. Relative paths resolve there. Place dedicated key files in a private subdirectory with owner `esimloop` and mode 0600. Service hardening hides home directories and physical devices.
- `/etc/esim-loop-end.env` is root-only. Installation generates an operator key once. Read or rotate it through a private administrative terminal. For subsequent mode changes edit `ESIM_MODE=panel` or `ESIM_MODE=run` there. Use unquoted `ESIM_` variables with URL-safe values for locally supplied secrets. Preserve the file across upgrades. Restart after changes.
- The installer does not alter the SSH server. For a remote panel, use an already authorized SSH connection from a trusted workstation. Forward the same local port with `ssh -N -L 127.0.0.1:8790:127.0.0.1:8790 user@your-host`. Verify the SSH server key. Visit `http://127.0.0.1:8790/` on that workstation. Never expose the panel port to the Internet.
- Review service events locally with `sudo journalctl -u esim-loop-end -n 50`. The unit supervises the worker directly. Avoid adding a second watchdog process. Check healthy upstreams independently after startup. Set the service stop timeout above the configured drain window.

### Backup and restore

Stop the service and print the backup ID. Store this ID privately before editing or upgrading.

~~~sh
sudo systemctl stop esim-loop-end
sudo /usr/bin/python3 -I deploy/install.py backup
~~~

To restore the desired file set `BACKUP_ID` to that identifier. Omit the restore command if you only needed a backup.

~~~sh
sudo /usr/bin/python3 -I deploy/install.py restore --backup-id "$BACKUP_ID"
sudo systemctl start esim-loop-end
~~~

Backups contain no key file contents. Keep separate protected copies of the configuration, environment file, CA, private keys and SSH trust material. The backup directory holds the 20 most recent normalized snapshots. An invalid live file requires manual offline replacement with a known-good copy first.

### Upgrade or remove

Run the same install command with a newly verified wheel and digest. Validate data flow, logs and configured routes. If activation fails during restart, the installer attempts to restore the previous executable link. To return to the prior installed wheel, use `sudo /usr/bin/python3 -I deploy/install.py rollback --start`. This swaps executable versions. Restore compatible configuration separately if needed. The systemd unit stays at the last installed version. Keep the prior unit and installer with your deployment record.

Use `sudo /usr/bin/python3 -I deploy/install.py uninstall` to disable and remove the unit and managed environments. The account, state, backups and environment file remain. Archive or delete those only after confirming they are no longer needed. A physical machine reboot and upgrades across different schema versions still need field verification.

## Docker Compose on Linux

Use Docker Engine with BuildKit and Compose v2.24 or later. The [Compose file](../compose.yaml) has two mutually exclusive profiles. Both use **Linux host networking** so that the engine can retain its loopback-only binds and reach host-local destinations. This shares the host network namespace. Use a trusted dedicated host. There are no Docker port publications, device mounts or system-bus mounts. A remote gateway configured to bind a non-loopback host address remains externally reachable according to the host firewall.

The image runs as UID and GID 10001 with the example in a named state volume. The Compose root filesystem is read-only, with a writable state volume and temporary directory. One instance owns a configuration. Never start both profiles together.

~~~sh
docker compose --profile engine up -d --build engine
docker compose --profile engine logs engine
docker compose --profile engine down
~~~

For the optional panel, create a private `.env.panel` file in the checkout with `ESIM_OPERATOR_KEY` and optionally `ESIM_VIEWER_KEY`. The commands below create it only when absent. Use a trusted editor to read the key. Administrators with Docker access can inspect container environments.

~~~sh
umask 077
test -e .env.panel || printf 'ESIM_OPERATOR_KEY=%s\n' "$(openssl rand -hex 32)" > .env.panel
docker compose --profile panel up -d --build panel
docker compose --profile panel logs panel
docker compose --profile panel down
~~~

The named volume survives `down`. Avoid `down -v` on a live installation. To replace the configuration, stop the running profile, back up the current configuration and validate a local candidate before replacing it. The following commands assume a self-contained direct configuration without external credential files.

~~~sh
docker compose --profile engine run --rm --no-deps engine backup /state/config.toml
docker compose --profile engine run --rm --no-deps -T --entrypoint sh engine -ec 'umask 077; cat > /state/config.new; esim-loop-end check /state/config.new; mv /state/config.new /state/config.toml' < local/config.toml
docker compose --profile engine up -d engine
~~~

For TLS or SSH use separate read-only mounts for dedicated keys and public trust files. Give UID 10001 permission to read them. Set required password variables through a private environment file on the selected profile. Keep keys and device tools outside the image. Restore a stopped volume with `docker compose --profile engine run --rm --no-deps engine restore /state/config.toml --backup-id "$BACKUP_ID"`.

## Windows user mode

From a PowerShell window in the checkout, install Python 3.12 and create a private working directory accessible only to your account. Use a local operator key from a password manager. The example runs in the foreground.

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: --require-hashes -r requirements.txt
.\.venv\Scripts\python.exe -m pip install --no-deps ".[all]"
.\.venv\Scripts\python.exe -m pip check
New-Item -ItemType Directory -Force local | Out-Null
if (-not (Test-Path local\config.toml)) { Copy-Item examples\local.toml local\config.toml }
.\.venv\Scripts\esim-loop-end.exe check local\config.toml
$secret = Read-Host "Operator key" -AsSecureString
$env:ESIM_OPERATOR_KEY = [System.Net.NetworkCredential]::new("", $secret).Password
try { .\.venv\Scripts\esim-loop-end.exe panel local\config.toml }
finally { Remove-Item Env:\ESIM_OPERATOR_KEY }
~~~

Open `http://127.0.0.1:8790/`. Use Ctrl+C to terminate the process. Default outbound TLS uses strict X.509 checks, hostname verification and platform trust loading. A configured `ca` supplies explicit trust material. SSH requires the configured host keys. Protect files with Windows ACLs. The Windows checks cover selected user-mode functions. Windows service installation, modem diagnostics, eUICC management and complete transport compatibility remain outside this verification.
