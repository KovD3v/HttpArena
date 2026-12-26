# syntax=docker/dockerfile:1.7
# Reproducible Docker entry for `http-arena/HttpArena` (`frameworks/terrane/`).
# Default builder uses the published multi-arch GHCR Terrane toolchain image;
# override `--build-arg TERRANE_IMAGE=terrane-local:dev` for local container tests.
ARG TERRANE_IMAGE=ghcr.io/bradwestness/terrane:0.14.0
FROM ${TERRANE_IMAGE} AS build

WORKDIR /app
COPY _plate.trn.v.md core.trn.v.md main.trn.v.md ./
COPY .trn ./.trn

RUN terrane verify core.trn.v.md \
 && terrane build . --native --no-verify -o /app/server

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates \
 && rm -rf /var/lib/apt/lists/*
COPY --from=build /app/server /server
EXPOSE 8080
CMD ["/server", "--host", "0.0.0.0", "--port", "8080"]
