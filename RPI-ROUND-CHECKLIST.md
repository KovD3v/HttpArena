# Raspberry Pi round: the standing routine

This file is on the `raspberry-pi-round` branch only (PR #1580, never merged).
When asked to "start a new round as always", do all of this.

## Before the round
1. Back up the branch: `git branch -f rpi-round-backup-<date> HEAD`.
2. Rebase onto the latest `origin/main`. Known conflicts:
   - `benchmark.sh` / `rpi.sh`: take main's side, then re-apply this branch's lines (`host_warmup` hook, JVM heap, JIT warm-up).
   - `frameworks/rage/Gemfile.lock`: take main's version, then run `bundle lock --add-platform aarch64-linux` (in the ruby image).
   - arm64 fixes main has made unnecessary: take main's version.
3. Force-push the branch (`--force-with-lease`).
4. Archive the previous raw results: `mv results-hosts/rpi results-hosts/rpi-<N>-<start date>` and `mv ~/rpi-tools/round.log ~/rpi-tools/round-<N>.log`.
5. Pre-seed `results-hosts/rpi/_status.tsv` with the `left out` lines (h2o, h2o-mruby, ktor-kronos, ktor-kronos-native: their builds freeze the Pi).

## Start
- Runner in tmux `round`: `HOST_PROFILE=rpi bash scripts/run_host_round.sh 2>&1 | tee -a ~/rpi-tools/round.log` (resumable).
- Publisher in tmux `publish`: `bash ~/rpi-tools/publish-results.sh`. First bump `BRANCH=rpi-round-<N>-results`, `ROUND_NO`, the "what changed" text and the `| <N> | <date> (running) |` sed for #1580. Then check that `~/rpi-tools/publish.log` says "waiting".
- Results always go out as `rpi-1` (same id, so links stay valid) in a **new results-only PR off main**. publish-results.sh opens it on its own once the runner exits.

## PR #1580 description
- Before the round: add a `| <N> | <date> (running) | <main commit> | – | will replace rpi-1 |` row and describe what's new. Source: `~/rpi-tools/pr-body-r<N>.md`.
- After the round: publish-results.sh fills in the row with counts and the results PR number.
- Use `gh api -X PATCH repos/http-arena/HttpArena/pulls/1580 -F body=@file`, because `gh pr edit` is broken. Fetch the current body only from inside the repo; an empty body blanks the description.

## While it runs
- Set up a **2 h watcher** (CronCreate, session-only) that checks the round isn't stuck: round.log advancing, runner and publish alive, no hung load-generator container, no throttling, enough disk, no reboot.
- No heavy work on the Pi during a run. Never edit a script in place while bash is executing it.
- If re-runs are planned after the round, stop the publish waiter first and run publish-results.sh by hand afterwards.
