FROM rust:1.99-bookworm AS build
WORKDIR /work
COPY Cargo.toml Cargo.lock build.rs benchmark.proto ./
RUN mkdir src && echo "fn main() {}" > src/main.rs && \
    cargo build --release --locked && \
    cargo clean --release -p httparena-akio && rm -rf src
COPY templates ./templates
COPY src ./src
RUN cargo build --release --locked

FROM debian:bookworm-slim AS runtime
COPY --from=build /work/target/release/httparena-akio /usr/local/bin/httparena-akio
ENV MIMALLOC_ALLOW_THP=0
EXPOSE 8080 8081 8082 8443 8443/udp 9000
ENTRYPOINT ["/usr/local/bin/httparena-akio"]

FROM runtime AS tuned
ENV AKIO_MODE=uring-eventloops

FROM runtime AS standard
ENV AKIO_MODE=epoll-workstealing
