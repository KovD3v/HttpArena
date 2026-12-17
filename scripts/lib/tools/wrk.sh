# scripts/lib/tools/wrk.sh — wrk dispatch + parse.
#
# Used for: static files (with a Lua rotation script for multi-URI workloads),
# json-tls and 8gbit (same pattern, TLS port). wrk is the sweet spot for
# multi-URI HTTP/1.1 tests because its Lua scripting is tiny and the output
# parser is trivial.

: "${WRK_CMD:=}"

# The checker json-tls's and static-tls's runs go under (--check--, tools/answers.sh)
source "$(dirname "${BASH_SOURCE[0]}")/answers.sh"

_wrk_cmd() {
    if [ -n "$WRK_CMD" ]; then
        printf '%s\n' $WRK_CMD
    else
        printf '%s\n' "$WRK"
    fi
}

# ── Build arguments ─────────────────────────────────────────────────────────

wrk_build_args() {
    local endpoint="$1" conns="$2" pipeline="$3" duration="$4"
    local -a cmd
    mapfile -t cmd < <(_wrk_cmd)

    case "$endpoint" in
        static-tls)
            cmd+=(-t "$THREADS" -c "$conns" -d "$duration" --latency
                  -s "$REQUESTS_DIR/static-rotate.lua"
                  "https://localhost:$H1TLS_PORT")
            ;;
        json-tls)
            cmd+=(-t "$THREADS" -c "$conns" -d "$duration" --latency
                  -s "$REQUESTS_DIR/json-tls-rotate.lua"
                  "https://localhost:$H1TLS_PORT")
            ;;
        8gbit)
            # POST /echo, 100 KB in and the same 100 KB back. wrk reports only
            # the bytes it READ, so the Transfer/sec it prints is the download
            # half; the input half is reconstructed in benchmark.sh from
            # rps x ECHO_BODY_BYTES.
            cmd+=(-t "$THREADS" -c "$conns" -d "$duration"
                  -s "$REQUESTS_DIR/8gbit-rotate.lua"
                  "https://localhost:$H1TLS_PORT")
            ;;
        *)
            fail "wrk_build_args: unknown endpoint '$endpoint'"
            ;;
    esac
    # their answers are checked while the load runs (tools/answers.sh)
    case "$endpoint" in
        json-tls|static-tls) cmd=(--check-- "$endpoint" "${cmd[@]}") ;;
    esac

    printf '%s\n' "${cmd[@]}"
}

wrk_run() {
    local -a check=()
    if [ "${1:-}" = "--check--" ]; then
        mapfile -t check < <(answers_checker "$2")
        shift 2
    fi
    timeout 45 "${check[@]}" taskset -c "$GCANNON_CPUS" "$@" 2>&1 || true
}

# ── Parse output ────────────────────────────────────────────────────────────

wrk_parse() {
    local output="$2"
    output=$(answers_verdict "$output") || return 1     # the answers checked while the load ran

    # "Requests/sec: 1283707.14"
    echo "rps=$(echo "$output" | grep -oP 'Requests/sec:\s+\K[\d.]+' | cut -d. -f1 || echo 0)"

    # "Latency   3.70ms    8.37ms 279.91ms   96.41%" — avg=$2, stdev=$3, max=$4.
    local lat
    lat=$(echo "$output" | grep "Latency" | head -1)
    echo "avg_lat=$(echo "$lat" | awk '{print $2}')"
    # "     99%    4.13ms", printed under "Latency Distribution" with --latency.
    # wrk records every request in its histogram with or without the flag, which
    # only prints it. Without that line p99 stays empty: max is one request, not
    # a percentile, as h2load_parse decides for h2load.
    echo "p99_lat=$(echo "$output" | awk '$1 == "99%" {print $2; exit}')"

    echo "reconnects=0"
    echo "bandwidth=$(echo "$output" | grep -oP 'Transfer/sec:\s+\K\S+' | head -1 || echo 0)"

    # wrk only knows "X requests in Ys, ZGB read" — all are treated as 2xx.
    local total_reqs
    total_reqs=$(echo "$output" | grep -oP '(\d+) requests in' | grep -oP '\d+' | head -1 || echo 0)
    echo "status_2xx=$total_reqs"
    echo "status_3xx=0"; echo "status_4xx=0"; echo "status_5xx=0"
}
