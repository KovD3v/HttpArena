# Measurement only, not an entry: the I/O ceiling of an HTCPCP pot in C (epoll lnodelay bufs once workers=16 pin stats).
FROM debian:trixie-20261123-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS build
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY pot.c .
RUN gcc -O2 -o pot pot.c

FROM debian:trixie-20261123-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0
COPY --from=build /src/pot /pot
EXPOSE 8080
CMD ["/pot", "epoll", "lnodelay", "bufs", "once", "workers=16", "pin", "stats"]
