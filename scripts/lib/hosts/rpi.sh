# scripts/lib/hosts/rpi.sh — host profile for a Raspberry Pi 4 (4x Cortex-A72,
# 4 GB, arm64; HOST_PROFILE=rpi).
#
# The server gets cores 0-1 and the load generators cores 2-3. Connection counts
# are scaled to what two A72 cores and 4 GB can hold, and the profile set is cut
# to the ones that still mean something at this size:
#
#   - latency-1m / latency-500k-8cpu / 8gbit pin a rate far above what the box
#     can offer, so they would measure the generator. latency-10k stays: 10K
#     req/s is a real load here, which is the point of that profile.
#   - h3, gateway and production-stack need images and sidecars that do not fit
#     next to the server on four cores.
#   - async-db and fortunes need Postgres on the same four cores, which would
#     compete with both sides of the measurement.

# ── Load generators ─────────────────────────────────────────────────────────
LOADGEN_DOCKER=true
# No HTTP/3 profile runs here, so the h2load-h3 image need not be built.
SKIP_H3_LOADGEN=true

SERVER_CPUS="0-1"
GCANNON_CPUS="2-3"
export GCANNON_CPUS

THREADS=2
ASYNC_THREADS=2
H2THREADS=2
H3THREADS=2

ZRK_RATE_LATENCY_10K=10000

# ── Profiles ────────────────────────────────────────────────────────────────
# Entries are overridden one by one: profiles this host skips stay defined so
# a meta.json subscribing to them still validates; PROFILE_ORDER decides what runs.
PROFILES[baseline]="1|0|$SERVER_CPUS|256|"
PROFILES[limited-conn]="1|10|$SERVER_CPUS|256|"
PROFILES[json-comp]="1|0|$SERVER_CPUS|256|json-compressed"
PROFILES[json-tls]="1|0|$SERVER_CPUS|256|json-tls"
PROFILES[static-tls]="1|200|$SERVER_CPUS|128|static-tls"
PROFILES[baseline-h2]="1|0|$SERVER_CPUS|64|h2"
PROFILES[static-h2]="1|0|$SERVER_CPUS|64|static-h2"
PROFILES[baseline-h2c]="1|0|$SERVER_CPUS|64,256|h2c"
PROFILES[json-h2c]="1|0|$SERVER_CPUS|256|json-h2c"
PROFILES[unary-grpc]="1|0|$SERVER_CPUS|64|grpc"
PROFILES[unary-grpc-tls]="1|0|$SERVER_CPUS|64|grpc-tls"
PROFILES[echo-ws]="1|0|$SERVER_CPUS|256,1024|ws-echo"
PROFILES[echo-ws-pipeline]="16|0|$SERVER_CPUS|256|ws-echo"
PROFILES[echo-ws-limited]="1|10|$SERVER_CPUS|256|ws-echo"
PROFILES[latency-10k]="1|0|$SERVER_CPUS|128|latency-10k"
# 10 ms wait, 4096 held connections: ceiling 409K rps, far above what two
# cores serve, so the ceiling never decides the result.
PROFILES[async]="1|0|$SERVER_CPUS|4096|async"

PROFILE_ORDER=(
    baseline limited-conn
    json-comp json-tls
    static-tls
    baseline-h2 static-h2
    baseline-h2c json-h2c
    unary-grpc unary-grpc-tls
    echo-ws echo-ws-pipeline echo-ws-limited
    latency-10k
    async
)

# ── Run behaviour ───────────────────────────────────────────────────────────
# JVM and Clojure servers take well over the default 30 s to answer on two
# cores at 1.2 GHz; a server that is merely slow to start is not a failure.
READY_TIMEOUT=120
# Stop a framework at the first profile its server does not come up for.
FAIL_FAST=true

# JVM heap ceiling as a share of RAM. Containers run without a memory limit, so
# a JVM sizes its default max heap at 25% of RAM: effectively unbounded on the
# bench host, but only ~950 MB on this 4 GB board. 50% (~1.9 GB) brings the Pi
# closer to the bench host's "heap is not the limit". In an A/B on jooby,
# hirundo, ktor-tuned and vertx it was never clearly slower, and jooby (the one
# server that grows its heap past 1 GB under async load) gained ~10%.
# Passed as JDK_JAVA_OPTIONS (read by the java launcher, JDK 9+), which leaves an
# image's own JAVA_TOOL_OPTIONS alone and loses to explicit -Xmx/-XX flags in
# its command. Set RPI_JVM_HEAP_PCT= (empty) for the JVM default.
RPI_JVM_HEAP_PCT="${RPI_JVM_HEAP_PCT-50}"
SERVER_ENV=()
if [ -n "$RPI_JVM_HEAP_PCT" ]; then
    SERVER_ENV+=("JDK_JAVA_OPTIONS=-XX:MaxRAMPercentage=$RPI_JVM_HEAP_PCT")
fi

# JIT warm-up. On two A72 cores a JIT runtime is still compiling its hot paths
# through all three 5 s runs: in round 6 the JVM servers' run 3 was a median
# 5.4x their run 1 (and still 1.4x run 2), .NET's 3.9x, while every native or
# interpreted language sat at 1.00x. The best-of-3 then reported a server
# halfway through its warm-up, not the server. So servers in these languages
# get unmeasured rounds of the profile's own load first, until throughput stops
# climbing (two rounds in a row each within JIT_WARMUP_SETTLE_PCT of the one
# before; on a fixed-rate profile, CPU per request stops falling: a server that
# cannot hold the rate is at full CPU either way), at most JIT_WARMUP_MAX rounds.
# One flat round is not enough: spring-boot went 415, 678, 1418, 1556 and then
# 2.0K, 2.8K, 4.1K req/s. The measured runs that follow are unchanged (same
# load, same best-of-3, same cool-down before them), so they compare with every
# other framework's, whose runs are steady from the first. Set JIT_WARMUP_LANGS= (empty) to turn it off.
JIT_WARMUP_LANGS="${JIT_WARMUP_LANGS-Java Kotlin Scala Clojure C# F#}"
JIT_WARMUP_DURATION="${JIT_WARMUP_DURATION:-10s}"
JIT_WARMUP_MAX="${JIT_WARMUP_MAX:-15}"
JIT_WARMUP_SETTLE_PCT="${JIT_WARMUP_SETTLE_PCT:-10}"
# Idle seconds after each warm-up round. Under full load on two cores the JIT's
# compiler threads get little CPU and its queue backs up; it drains when the
# load stops. Without the pause spring-boot "settled" at 1.6K req/s and then
# measured 2.1K, 2.7K, 3.7K across runs with a cool-down before each; with it,
# it climbs for 9 rounds to 6.1K and then measures 5.9K, 6.0K, 6.0K.
JIT_WARMUP_PAUSE="${JIT_WARMUP_PAUSE:-5}"

# Called by run_one (benchmark.sh) once the server is up, before the measured
# runs; sees run_one's locals (CONNS, PROF_*, GCANNON_CPUS, THREADS).
host_warmup() {
    local endpoint="$1" fn="${2//-/_}"
    [ -n "$JIT_WARMUP_LANGS" ] || return 0
    case " $JIT_WARMUP_LANGS " in *" ${LANGUAGE:-?} "*) ;; *) return 0 ;; esac
    local fixed=false
    case "$endpoint" in latency-1m|latency-10k|8gbit|connections-1m) fixed=true ;; esac

    local -a args
    mapfile -t args < <("${fn}_build_args" "$endpoint" "$CONNS" "$PROF_PIPELINE" \
        "$JIT_WARMUP_DURATION" "$PROF_REQ")
    echo ""
    info "JIT warm-up ($LANGUAGE): rounds of $JIT_WARMUP_DURATION until $($fixed && echo "CPU per request stops falling" || echo "throughput stops climbing") (<${JIT_WARMUP_SETTLE_PCT}%), at most $JIT_WARMUP_MAX"
    local i out metrics cur rps prev="" flat=0 settled=false
    for i in $(seq 1 "$JIT_WARMUP_MAX"); do
        cpu_acct_start "$CONTAINER_NAME"
        out=$("${fn}_run" "${args[@]}" 2>&1) || true
        cpu_acct_stop
        cur=""
        if metrics=$("${fn}_parse" "$endpoint" "$out" 2>/dev/null); then
            rps=$(sed -n 's/^rps=//p' <<<"$metrics" | head -1)
            cur=$rps
            # Fixed rate: CPU nanoseconds per request (lower is better).
            if $fixed; then
                cur=""
                [ "${rps:-0}" -gt 0 ] 2>/dev/null && [ -n "${CPU_ACCT_USEC:-}" ] \
                    && cur=$(( CPU_ACCT_USEC * 1000 / (rps * ${JIT_WARMUP_DURATION%s}) ))
            fi
        fi
        if ! [ "${cur:-0}" -gt 0 ] 2>/dev/null; then
            info "  warm-up $i: no reading"; prev=""; flat=0; continue
        fi
        info "  warm-up $i: $($fixed && echo "$rps req/s, $cur ns CPU/req" || echo "$cur req/s")"
        if [ -n "$prev" ]; then
            if $fixed; then
                # CPU no longer falls by more than SETTLE%.
                if [ $(( cur * 100 )) -ge $(( prev * (100 - JIT_WARMUP_SETTLE_PCT) )) ]; then
                    flat=$(( flat + 1 )); else flat=0; fi
            else
                # Throughput no longer climbs by more than SETTLE%.
                if [ $(( cur * 100 )) -le $(( prev * (100 + JIT_WARMUP_SETTLE_PCT) )) ]; then
                    flat=$(( flat + 1 )); else flat=0; fi
            fi
        fi
        [ "$flat" -ge 2 ] && { settled=true; break; }
        prev=$cur
        sleep "$JIT_WARMUP_PAUSE"
    done
    if $settled; then info "JIT warm-up settled after $i rounds"
    else info "JIT warm-up stopped at $JIT_WARMUP_MAX rounds without settling"; fi
    cooldown "${COOLDOWN_RUN:-0}" "after the JIT warm-up"
}
