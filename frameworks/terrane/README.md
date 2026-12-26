# Terrane (`frameworks/terrane`)

Self-hosted, Z3-verified native AOT HTTP/1.1 engine entry for [Terrane](https://terrane.westness.cc) (`v0.14.0`), built from the pinned multi-arch toolchain image `ghcr.io/bradwestness/terrane:0.14.0` (`std/http` + `ext/http/server` `epoll`/`SO_REUSEPORT` worker pool, zero C runtime dependencies).

## Notes & Design

- **Pinned toolchain:** Built from `ghcr.io/bradwestness/terrane:0.14.0` on `debian:bookworm-slim` (verifying `core.trn.v.md` with Z3 before emitting the static native binary).
- **Worker sizing:** Automatically adapts to container CPU limits (`/proc/self/status` `Cpus_allowed_list:` and cgroup v2 `/sys/fs/cgroup/cpu.max`) and respects `DATABASE_MAX_CONN` when `DATABASE_URL` is configured.
- **Per-request computation:** Parses `/data/dataset.json` into typed in-memory values at startup (no pre-serialized JSON text) and serializes every `/json/{count}?m={mult}` response dynamically via `std/json/builder` with on-the-fly pure-Terrane gzip and Brotli compression.
- **PostgreSQL (`async-db`, `fortunes`):** Uses up to `4` non-blocking pipelined PostgreSQL connections per worker multiplexed directly onto the shared `ext/http/server::ConnPool` `epoll` loop via `ext/postgres` (zero-allocation row decoding, ABA-safe slot tokens, automatic lazy reconnect), and renders `/fortunes` with named-entity HTML escaping (`&lt;`, `&gt;`, `&amp;`, `&quot;`, `&#39;`) sorted in UTF-8 byte order.
