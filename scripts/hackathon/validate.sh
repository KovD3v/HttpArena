#!/usr/bin/env bash
# scripts/hackathon/validate.sh <entry> - the December Hackathon's validation: build the entry,
# start it, and check every HTCPCP rule against it (htcpcp.py validate: the rules one by one,
# all 23 coffee schemes, then 400 random requests). scripts/validate.sh hands an entry here when
# its meta.json lists htcpcp, so validate.yml runs it on every pull request, and entrants run it
# on their own machines.
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"
cd "$ROOT_DIR"

[ -n "${1:-}" ] || fail "usage: scripts/hackathon/validate.sh <entry>"
framework_load_meta "$1"
hk_entry "$FRAMEWORK" || fail "$FRAMEWORK/meta.json does not list htcpcp in its tests"

trap framework_stop EXIT
framework_build
framework_start htcpcp ""
hk_wait_ready || { dump_container_logs "$CONTAINER_NAME" || true; fail "$FRAMEWORK did not come up"; }

if python3 "$HK_DIR/htcpcp.py" validate --port "$PORT"; then
    info "PASS: $FRAMEWORK answers HTCPCP by the rules"
else
    dump_container_logs "$CONTAINER_NAME" || true
    fail "$FRAMEWORK does not answer HTCPCP by the rules"
fi
