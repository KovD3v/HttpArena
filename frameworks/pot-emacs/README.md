# pot-emacs

An HTCPCP coffee pot ([RFC 2324](https://www.rfc-editor.org/rfc/rfc2324)) for the December Hackathon, in Emacs Lisp, run by Emacs 30.1 in batch mode.

## How it works

- **One Emacs per CPU, one socket.** `socket-activate` (Debian's `sasa`) opens the listening socket on port 8080 and runs `run.sh`, which starts one `emacs --batch --fg-daemon -l pot.elc` per CPU (`nproc`). Each takes that socket over with `make-network-process :use-external-socket t`, and the kernel hands each new connection to whichever Emacs accepts it first.
- **Why not one Emacs.** Emacs waits on its connections with `select()`: it lowers its own open-file limit to `FD_SETSIZE` (1024) and closes any accepted connection above it. One Emacs holds 1,018 connections; the 4,096 of the benchmark need several.
- **Why `--fg-daemon`.** Emacs reads the socket systemd-style (`LISTEN_FDS`, `LISTEN_PID`) only when it starts as a daemon. `--batch` keeps it a batch job all the same.
- **Requests.** Each connection's filter keeps the bytes that are not yet a whole request on the process, answers every whole request (headers up to the blank line, then `Content-Length` bytes of body), and writes the answers in one `process-send-string`. A read may hold several requests or part of one. Connections stay open.

## Departures from Emacs's defaults

- `gc-cons-threshold` is 64 MiB, so a busy worker collects about three times a second.
- `process-error-pause-time` is 0: by default an error in a filter pauses all of Emacs for a second.
- `run.sh` ignores SIGPIPE, which a batch Emacs leaves at its default (fatal).
- Every 20 ms a timer deletes one closed connection, which makes Emacs drop them all from its process list. Emacs drops them itself only when it finds no input waiting, which never happens under steady load, and every wait walks the list: without the timer a worker fell from 50,000 answers a second to 8,500 within eight seconds.

## Pins

`debian:trixie-slim` by digest, `emacs-nox`, `emacs-bin-common` and `emacs-common` at `1:30.1+1-6+deb13u2`, `sasa` at `0.3-1`.
