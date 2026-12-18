# pot-brainfuck: an HTCPCP coffee pot in Brainfuck.
#
# pot.bf is the pot: it reads requests on stdin and writes the answers on stdout, one
# connection's worth. bf2c.c compiles Brainfuck to C, and gcc compiles that to a static
# binary with no C library. socat is the network: it accepts each connection, forks, and
# runs /pot with the connection as its stdin and stdout. gen.py wrote pot.bf; the build
# does not run it.

FROM debian:trixie-20261123-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS build
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        gcc=4:14.2.0-1 gcc-14=14.2.0-19 libc6-dev=2.41-12+deb13u6 \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY bf2c.c pot.bf ./
RUN gcc -O2 -o bf2c bf2c.c \
 && ./bf2c < pot.bf > pot.c \
 && gcc -O2 -static -nostdlib -fno-pie -no-pie -fno-stack-protector -o pot pot.c

FROM debian:trixie-20261123-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0
RUN apt-get update \
 && apt-get install -y --no-install-recommends socat=1.8.0.3-1+deb13u1 \
 && rm -rf /var/lib/apt/lists/*
COPY --from=build /src/pot /pot
EXPOSE 8080
# One socat per CPU, all listening on :8080 (SO_REUSEPORT), so that accepting and forking
# is not one process's job. The last one replaces the shell as PID 1, and docker stop's
# SIGTERM ends it, and with it the container.
CMD ["sh", "-c", "L='TCP-LISTEN:8080,fork,reuseaddr,reuseport,backlog=8192,nodelay'; i=1; while [ $i -lt $(nproc) ]; do socat -d0 $L EXEC:/pot,nofork & i=$((i+1)); done; exec socat -d0 $L EXEC:/pot,nofork"]
