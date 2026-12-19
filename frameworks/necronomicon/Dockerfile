# Necronomicon, an HTTP/1.1 framework in COBOL, built from its repository at a pinned
# commit; GnuCOBOL 3.2 from Debian trixie, the base image pinned by tag and digest and
# the compiler by package version. Only the application - routes and handlers - lives
# in this entry.
FROM debian:trixie-20261123-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS build
RUN apt-get update \
 && apt-get install -y --no-install-recommends gnucobol3=3.2-3 make curl ca-certificates \
      libssl-dev libdeflate-dev \
 && rm -rf /var/lib/apt/lists/*
ARG NECRONOMICON_COMMIT=30e6d8f2571aa3431803d59c473ee3e9beb3dc8c
RUN mkdir -p /src/necronomicon \
 && curl -LSs "https://github.com/MDA2AV/Necronomicon/archive/${NECRONOMICON_COMMIT}.tar.gz" \
      | tar --strip-components=1 -xz -C /src/necronomicon \
 && make -C /src/necronomicon
WORKDIR /src/app
COPY app.cob .
# -fstatic-call: a CALL "socket" or "nec-write" is a plain C call
RUN cobc -x -free -O2 -fstatic-call -I /src/necronomicon/copy -A -Wno-builtin-declaration-mismatch \
      -o arena app.cob /src/necronomicon/build/libnecronomicon.a -ldeflate -lssl -lcrypto

FROM debian:trixie-20261123-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0
RUN apt-get update \
 && apt-get install -y --no-install-recommends libcob4t64=3.2-3 libssl3t64 libdeflate0 \
 && rm -rf /var/lib/apt/lists/*
COPY --from=build /src/app/arena /arena
EXPOSE 8080 8081
CMD ["/arena"]
