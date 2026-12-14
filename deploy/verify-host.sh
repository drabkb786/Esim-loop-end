#!/usr/bin/env bash
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
test -z "$(getent passwd esimloop || true)"
test ! -e /opt/esim-loop-end
test ! -e /etc/systemd/system/esim-loop-end.service
test ! -e /var/lib/esim-loop-end
test ! -e /etc/esim-loop-end.env
sudo apt-get update -qq
sudo apt-get install -y python3-venv
service=esim-loop-end.service
install_cmd=(sudo /usr/bin/python3 deploy/install.py)
trap '"${install_cmd[@]}" uninstall' EXIT
for build in 1 2; do
    SOURCE_DATE_EPOCH=$((1800000000 + 10 * build)) python -m pip wheel . --no-deps -w "dist/$build"
    artifact=$(find "dist/$build" -name '*.whl' -print -quit)
    digest=$(sha256sum "$artifact" | cut -d ' ' -f1)
    "${install_cmd[@]}" install --wheel "$artifact" --sha256 "$digest" --panel --start
    sudo systemd-analyze verify "$service"
    systemctl is-enabled "$service"
    curl --fail --silent --retry 4 --retry-connrefused http://127.0.0.1:8790/ | grep -q 'Local console'
    if [ "$build" = 1 ]; then
        initial=$(readlink /opt/esim-loop-end/current)
        sudo systemctl stop "$service"
        id=$("${install_cmd[@]}" backup)
        "${install_cmd[@]}" restore --backup-id "$id"
        sudo systemctl start "$service"
    else
        test "$(readlink /opt/esim-loop-end/current)" != "$initial"
    fi
done
"${install_cmd[@]}" rollback
test "$(readlink /opt/esim-loop-end/current)" = "$initial"
systemctl is-active --quiet "$service"
"${install_cmd[@]}" uninstall
trap - EXIT
test ! -e /etc/systemd/system/esim-loop-end.service
sudo test -f /var/lib/esim-loop-end/config.toml
