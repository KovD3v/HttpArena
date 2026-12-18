#!/bin/sh
# socket-activate opened the listening socket on fd 3 and set LISTEN_FDS=1.
# One Emacs per CPU the container may run on (POT_WORKERS sets another count)
# serves on that socket. Emacs takes a socket over (`:use-external-socket') only
# as a daemon whose pid is LISTEN_PID, the way systemd hands sockets over, so
# each runs as --batch --fg-daemon, with its own pid in LISTEN_PID.
#
# A batch Emacs leaves SIGPIPE at its default, so a write to a connection the
# client has reset can kill it. Ignored here, and so in every Emacs, that write
# is an error, which pot.el answers by dropping the connection.
trap '' PIPE

workers=${POT_WORKERS:-$(nproc)}
i=1
while [ "$i" -lt "$workers" ]; do
    sh -c 'export LISTEN_PID=$$; exec emacs --batch --fg-daemon -Q -l /pot/pot.elc' &
    i=$((i + 1))
done
export LISTEN_PID=$$
exec emacs --batch --fg-daemon -Q -l /pot/pot.elc
