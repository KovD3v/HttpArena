# akio

HttpArena entry for [akio](https://github.com/lesismal/akio) (`akio-rs` 1.0.0) running in **epoll work-stealing** mode (`Backend::Epoll` + `Scheduling::WorkStealing`).

## Architecture

- Single Rust binary serving all protocols via one `akio::Engine` and shared `akio_http::Router`:
  - `:8080/tcp` — HTTP/1.1, HTTP/2 prior knowledge, WebSocket echo (`/ws` via `akio-ws`), gRPC h2c (`akio-grpc` + `akio-protobuf`).
  - `:8082/tcp` — HTTP/2 cleartext (h2c).
  - `:8081/tcp` — HTTP/1.1 over `akio-tls` (ALPN `http/1.1`).
  - `:8443/tcp` — HTTP/2 + HTTP/1.1 over `akio-tls` (ALPN `h2`, `http/1.1`) and gRPC over TLS.
  - `:8443/udp` — HTTP/3 over `akio-h3` / `akio-quic`.
  - `:9000/tcp` — Opt-in TLS hardening listener (`/certs-tls`) with live certificate rotation via `akio::tls::CertStore`.
- Static files served through `akio_http::files::Files` with inotify watch (`watch(true)`) and precompressed `.br`/`.zst`/`.gz` twin lookup.
- Compression through `akio_http::middleware::compress` (default gzip level 6, `min_bytes = 200`).
- Database (`async-db`, `fortunes`) and `production-stack` cache-aside (L1 sharded map + L2 Redis + Postgres) run on a dedicated bounded `akio::Pool` sized to `DATABASE_MAX_CONN` with thread-local prepared Postgres statements and Redis connections.
- Gateway (`gateway-64`, `gateway-h3`, `production-stack`) edge uses `akio_http::client::Client` with non-blocking callbacks.
- `MIMALLOC_ALLOW_THP=0` avoids transparent huge page RSS inflation in memory-capped containers; `HttpConfig::encode_into_send_queue = true` encodes inline HTTP/1 responses directly into the send queue.
