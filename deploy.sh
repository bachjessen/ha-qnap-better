#!/usr/bin/env bash
# Deploy the forked qnap integration to the Home Assistant host.
#
# The folder lands in custom_components/qnap, which overrides the core
# integration of the same domain. Because the domain is unchanged, the existing
# config entry, entity ids and their history are all preserved.
#
# Usage:
#   ./deploy.sh            validate, show what would change, do nothing
#   ./deploy.sh --apply    validate, deploy, restart HA
#
# Removing the fork is just: rm -rf the remote folder and restart. Core takes
# over again.

set -euo pipefail

# Override any of these in the environment, for example:
#   HA_SSH_HOST=nas-ha HA_URL=http://10.0.0.5:8123 ./deploy.sh --apply
HOST="${HA_SSH_HOST:-homeassistant}"
REMOTE_CONFIG="${HA_CONFIG_DIR:-/root/homeassistant}"
REMOTE_DIR="$REMOTE_CONFIG/custom_components/qnap"
LOCAL_DIR="$(cd "$(dirname "$0")" && pwd)/custom_components/qnap"
HA_URL="${HA_URL:-http://homeassistant.local:8123}"
TOKEN_FILE="${HA_TOKEN_FILE:-$HOME/.ha_token}"
CONTAINER="${HA_CONTAINER:-homeassistant}"

APPLY=0
[[ "${1:-}" == "--apply" ]] && APPLY=1

echo "== validating locally"

# The container runs a newer Python than most dev machines, and the integration
# uses 3.12+ syntax (type aliases). Compile with the container's interpreter so
# a syntax error is caught here rather than at HA startup.
for f in "$LOCAL_DIR"/*.py; do
  name="$(basename "$f")"
  if ssh "$HOST" "docker exec -i $CONTAINER python3 -c 'import sys; compile(sys.stdin.read(), \"$name\", \"exec\")'" < "$f"; then
    echo "  OK   $name"
  else
    echo "  FAIL $name (syntax)"; exit 1
  fi
done

for f in "$LOCAL_DIR"/*.json; do
  python3 -c "import json,sys; json.load(open(sys.argv[1]))" "$f" \
    && echo "  OK   $(basename "$f")" \
    || { echo "  FAIL $(basename "$f") (json)"; exit 1; }
done

# manifest must carry a version or HA refuses to load a custom integration.
python3 - "$LOCAL_DIR/manifest.json" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
assert m.get("version"), "manifest.json needs a version for custom integrations"
assert m.get("domain") == "qnap", "domain must stay 'qnap' to override core"
print(f"  OK   manifest domain={m['domain']} version={m['version']}")
PY

echo
echo "== remote state"
if ssh "$HOST" "test -d $REMOTE_DIR"; then
  echo "  fork already deployed, files differing from local:"
  for f in "$LOCAL_DIR"/*; do
    name="$(basename "$f")"
    if ssh "$HOST" "test -f $REMOTE_DIR/$name" ; then
      if ! ssh "$HOST" "cat $REMOTE_DIR/$name" | diff -q - "$f" >/dev/null; then
        echo "    changed: $name"
      fi
    else
      echo "    new:     $name"
    fi
  done
else
  echo "  not deployed yet, core integration is active"
fi

if [[ "$APPLY" -eq 0 ]]; then
  echo
  echo "dry run, nothing deployed. Re-run with --apply."
  exit 0
fi

echo
echo "== deploying"
ssh "$HOST" "mkdir -p $REMOTE_DIR"
scp -q "$LOCAL_DIR"/*.py "$LOCAL_DIR"/*.json "$HOST:$REMOTE_DIR/"
ssh "$HOST" "rm -rf $REMOTE_DIR/__pycache__"
echo "  files copied"

echo
echo "== restarting HA (a custom integration only loads at startup)"
TOKEN="$(cat "$TOKEN_FILE")"
curl -s -o /dev/null -X POST \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  "$HA_URL/api/services/homeassistant/restart" || true

echo -n "  waiting for HA"
for _ in $(seq 1 120); do
  if curl -s -f -o /dev/null -H "Authorization: Bearer $TOKEN" "$HA_URL/api/states/sensor.qnap_status" 2>/dev/null; then
    echo " back up"
    break
  fi
  echo -n "."
  sleep 1
done

echo
echo "== verifying the fork is the one that loaded"
ssh "$HOST" "docker logs --since=3m $CONTAINER 2>&1" \
  | sed 's/\x1b\[[0-9;]*m//g' \
  | grep -iE "custom integration 'qnap'|We found a custom integration qnap" \
  | head -3 || echo "  (no custom-integration line found, check manually)"
