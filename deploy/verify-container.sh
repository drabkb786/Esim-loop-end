#!/usr/bin/env bash
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
test ! -e .env.panel
umask 077
printf 'ESIM_OPERATOR_KEY=%s\n' "$(openssl rand -hex 32)" > .env.panel
trap 'docker compose --profile panel --profile engine down -v; rm -f .env.panel' EXIT
docker compose --profile engine config --quiet
docker compose --profile panel build panel
docker compose --profile panel run --rm --no-deps panel check /state/config.toml
docker compose --profile panel up -d panel
curl --fail --silent --retry 6 --retry-connrefused http://127.0.0.1:8790/ | grep -q 'Local console'
test "$(docker compose --profile panel exec -T panel id -u)" = 10001
docker compose --profile panel stop panel
docker compose --profile engine up -d engine
python -m http.server 18000 --bind 127.0.0.1 --directory examples &
origin=$!
curl --fail --silent --retry 6 --retry-connrefused --retry-all-errors http://127.0.0.1:18080/local.toml | cmp examples/local.toml -
kill "$origin"
