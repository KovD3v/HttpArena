#!/usr/bin/env bash
# scripts/hackathon/benchmark.sh <entry> [profile] [--save] - the December Hackathon's benchmark:
# HTCPCP over HTTP/1.1, gcannon sending 256 templates (htcpcp.py requests) over 4,096
# connections, after the entry has passed a quick validation. scripts/benchmark.sh hands an
# entry here when its meta.json lists htcpcp, so /benchmark on a pull request and the
# Benchmark workflow run it like any other entry, and their saves, results comment and logs
# work unchanged: the result is written where benchmark.sh writes its own,
# results/htcpcp/<connections>/<entry>.json, and the log carries the lines the comment reads.
#
# Requests per second counts the 418s and 406s as well as the 200s: they are right answers.
# A quarter of the templates answer 4xx, and a run whose answers are not split that way
# (within HK_MIX_TOLERANCE) does not count - a server that answers everything alike is wrong.
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"
cd "$ROOT_DIR"

SAVE_RESULTS=false
POSITIONAL=()
for arg in "$@"; do
    case "$arg" in
        --save) SAVE_RESULTS=true ;;
        *)      POSITIONAL+=("$arg") ;;
    esac
done
[ -n "${POSITIONAL[0]:-}" ] || fail "usage: scripts/hackathon/benchmark.sh <entry> [htcpcp] [--save]"
case ",${POSITIONAL[1]:-htcpcp}," in
    *,htcpcp,*) ;;
    *) info "skip: a hackathon entry runs htcpcp only, not ${POSITIONAL[1]}"; exit 0 ;;
esac

framework_load_meta "${POSITIONAL[0]}"
hk_entry "$FRAMEWORK" || fail "$FRAMEWORK/meta.json does not list htcpcp in its tests"
parse_profile "${PROFILES[htcpcp]}"
CONNS="$PROF_CONNS"

# The host is tuned as benchmark.sh tunes it, after the build (the tuning restarts the docker
# daemon) and before anything is measured; SKIP_TUNE=true leaves it alone, as there.
trap 'framework_stop; if [ "${SKIP_TUNE:-}" != "true" ]; then system_restore; fi' EXIT
framework_build
if [ "${SKIP_TUNE:-}" != "true" ]; then system_tune; else info "skipping system tuning as requested (SKIP_TUNE=true)"; fi
share_4xx=$(python3 "$HK_DIR/htcpcp.py" requests "$REQUESTS_DIR/htcpcp" --seed "$HK_SEED" --count "$HK_TEMPLATES")
info "$HK_TEMPLATES templates in requests/htcpcp, $share_4xx of them answered 4xx"

cooldown "$COOLDOWN_TEST" "before htcpcp at ${CONNS}c"
banner "$FRAMEWORK / htcpcp / ${CONNS}c (tool=gcannon)"
framework_start htcpcp "$PROF_CPU"
hk_wait_ready || { dump_container_logs "$CONTAINER_NAME" || true; fail "$FRAMEWORK did not come up"; }
python3 "$HK_DIR/htcpcp.py" validate --quick --port "$PORT" \
    || { dump_container_logs "$CONTAINER_NAME" || true; fail "$FRAMEWORK answers HTCPCP wrongly: not benchmarked"; }

gc_args=("http://localhost:$PORT" --raw-dir "$REQUESTS_DIR/htcpcp" --seed "$HK_SEED"
         -c "$CONNS" -t "$THREADS" -d "$HK_DURATION" -p "$PROF_PIPELINE" -r "$PROF_REQ")

# one run: sets RUN[...] from gcannon's output; fails when the answers' split is off
declare -A RUN
measure() {
    local output line
    output=$(gcannon_run "${gc_args[@]}")
    printf '%s\n' "$output"
    RUN=()
    while IFS='=' read -r k v; do [ -n "$k" ] && RUN[$k]="$v"; done < <(gcannon_parse htcpcp "$output")
    local dur
    dur=$(grep -oP 'requests in \K[\d.]+' <<< "$output" | head -1)
    read -r RUN[rps] RUN[share_4xx] < <(awk -v a="${RUN[status_2xx]:-0}" -v b="${RUN[status_4xx]:-0}" -v d="${dur:-0}" \
        'BEGIN { n = a + b; printf "%d %.4f\n", (d > 0 ? n / d : 0), (n > 0 ? b / n : 0) }')
    line="2xx ${RUN[status_2xx]:-0}, 4xx ${RUN[status_4xx]:-0} ($(awk -v s="${RUN[share_4xx]}" 'BEGIN{printf "%.1f", s*100}')%), 5xx ${RUN[status_5xx]:-0}"
    if awk -v got="${RUN[share_4xx]}" -v want="$share_4xx" -v tol="$HK_MIX_TOLERANCE" \
           'BEGIN { d = got - want; exit !((d < 0 ? -d : d) <= tol && got > 0) }'; then
        info "answers: $line"
    else
        warn "answers: $line - want $(awk -v s="$share_4xx" 'BEGIN{printf "%.1f", s*100}')% 4xx: this run does not count"
        return 1
    fi
}

info "warm-up run (not counted)"
measure > /dev/null || true

declare -A BEST
best_rps=0 best_cpu="0%" best_mem="0MiB"
for run in $(seq 1 "$HK_RUNS"); do
    cooldown "$COOLDOWN_RUN" "before run $run"
    echo "--- run $run of $HK_RUNS ---"
    stats_start "$CONTAINER_NAME"
    ok=true
    measure || ok=false
    stats_stop
    $ok || continue
    info "run $run: ${RUN[rps]} req/s, CPU $STATS_AVG_CPU, memory $STATS_PEAK_MEM"
    if [ "${RUN[rps]}" -gt "$best_rps" ]; then
        best_rps="${RUN[rps]}" best_cpu="$STATS_AVG_CPU" best_mem="$STATS_PEAK_MEM"
        BEST=()
        for k in "${!RUN[@]}"; do BEST[$k]="${RUN[$k]}"; done
    fi
done

[ "$best_rps" -gt 0 ] || { dump_container_logs "$CONTAINER_NAME" || true; fail "no run of $FRAMEWORK counted"; }

dir="$RESULTS_DIR/htcpcp/$CONNS"
mkdir -p "$dir"
cat > "$dir/${FRAMEWORK}.json" <<EOF
{
  "framework": "$DISPLAY_NAME",
  "language": "$LANGUAGE",
  "rps": $best_rps,
  "avg_latency": "${BEST[avg_lat]:-}",
  "p99_latency": "${BEST[p99_lat]:-}",
  "cpu": "$best_cpu",
  "memory": "$best_mem",
  "connections": $CONNS,
  "threads": $THREADS,
  "duration": "$HK_DURATION",
  "pipeline": $PROF_PIPELINE,
  "bandwidth": "${BEST[bandwidth]:-0}",
  "reconnects": ${BEST[reconnects]:-0},
  "status_2xx": ${BEST[status_2xx]:-0},
  "status_3xx": ${BEST[status_3xx]:-0},
  "status_4xx": ${BEST[status_4xx]:-0},
  "status_5xx": ${BEST[status_5xx]:-0}
}
EOF
info "saved ${dir#$ROOT_DIR/}/${FRAMEWORK}.json"
echo ""; echo "=== Best: ${best_rps} req/s (CPU: $best_cpu, Mem: $best_mem) ==="
save_benchmark_logs htcpcp "$CONNS"

if [ "$SAVE_RESULTS" = "true" ] && [ "$RESULTS_DIR" = "$ROOT_DIR/results" ]; then
    info "rebuilding site/data/*.json"
    python3 "$SCRIPT_DIR/rebuild_site_data.py" --root "$ROOT_DIR"
fi
