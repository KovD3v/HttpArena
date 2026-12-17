# scripts/lib/tools/answers.sh — the answers of the scored HTTP/1.1 profiles,
# checked while the load runs (scripts/answer_checker.py). json has its own
# check, scripts/json_checker.py (tools/gcannon.sh).
#
# Sourced by tools/gcannon.sh, tools/wrk.sh and tools/zrk.sh. A checked
# profile's arguments begin with `--check-- <profile>` (gcannon_build_args,
# wrk_build_args, zrk_build_args; CON-1M's held-connection run is checked by
# _gcannon_hold_run); the run function takes the marker off and runs the
# generator under the checker, on the generator's CPUs, and the parser reads
# the verdict the checker prints last. A run counts only if at least
# ANSWER_CHECK_MIN answers were checked while it ran, and every one was right.
# Nothing else carries the marker - the hackathon's htcpcp, a generator run by
# hand - so nothing else is checked.

ANSWER_CHECK_MIN="${ANSWER_CHECK_MIN:-20}"
# The seed gcannon fills baseline's and json-comp's placeholders from. Unset,
# every round gets a new one, the warm-up too (answers_seed): with one seed for
# all of them, every run would send the same numbers again, and a server that
# kept the answers of the first would serve the others from them. The numbers
# are as wide whatever the seed, so the work is the same.
ANSWER_SEED="${ANSWER_SEED:-}"

ANSWER_CHECKER="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/answer_checker.py"

# answers_checker <profile>: the command a checked generator runs under, a word a line.
answers_checker() {
    printf '%s\n' taskset -c "$GCANNON_CPUS" python3 "$ANSWER_CHECKER" \
        --profile "$1" --min "$ANSWER_CHECK_MIN" --
}

# answers_seed <profile>: one round's seed for the placeholders, said in the log.
answers_seed() {
    local seed="${ANSWER_SEED:-}"
    [ -n "$seed" ] || seed=$(od -An -N8 -tu8 /dev/urandom | tr -d ' ')
    echo "[answers] $1: placeholders from --seed $seed (ANSWER_SEED=$seed sends the same numbers again)" >&2
    echo "$seed"
}

# answers_verdict <output>: the output without the checker's verdict, its last
# line, which goes to the log. Fails when the verdict says the run does not
# count. An output without one, a profile that is not checked, passes as it is.
answers_verdict() {
    local line
    line=$(grep -a '^ANSWERCHECK ' <<< "$1" | tail -1) || true
    if [ -n "$line" ]; then
        echo "[answers] ${line#ANSWERCHECK }" >&2
    fi
    printf '%s\n' "${1%$'\n'ANSWERCHECK *}"
    [[ -z "$line" || "$line" == "ANSWERCHECK ok "* ]]
}
