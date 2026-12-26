FROM debian:trixie-slim AS build

ARG LIMEN_VERSION=0.9.20
ARG LIMEN_SHA256=d7032a9bb2cef413e29478b23ee4a5ffe9184cde156f4fb2d420662fb74fe9dd

RUN apt-get -qq update && \
    apt-get -qy install --no-install-recommends ca-certificates curl gcc libc6-dev libssl-dev && \
    curl -fsSL -o /tmp/limen.deb https://alfonsocampodonico.github.io/limen-apt/pool/main/l/limen/limen_${LIMEN_VERSION}_amd64.deb && \
    echo "${LIMEN_SHA256}  /tmp/limen.deb" | sha256sum -c - && \
    apt-get -qy install --no-install-recommends /tmp/limen.deb && \
    rm -rf /tmp/limen.deb /var/lib/apt/lists/*

WORKDIR /app
COPY main.lmn ./
RUN limen build main.lmn -o /server

FROM debian:trixie-slim
RUN apt-get -qq update && \
    apt-get -qy install --no-install-recommends libssl3t64 && \
    rm -rf /var/lib/apt/lists/*
COPY --from=build /server /server
EXPOSE 8082 8443 8443/udp
# A Limen program reaches only what it is granted here.
CMD ["/server", "--grant", "fs=/data:ro", "--grant", "folder=certs=/certs:ro", "--grant", "listen=0.0.0.0", "--grant", "listen=0.0.0.0:8443/udp"]
