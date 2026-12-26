# httparena/main

Multi-core `SO_REUSEPORT` HTTP/1.1 server entrypoint for `http-arena/HttpArena` on port `8080`
(configurable via `--port` / `$PORT`, `--workers`, `--uring`, `--dataset` / `$DATASET_PATH`,
`--static-dir` / `$STATIC_DIR`, and `$DATABASE_URL`).

## Permissions
- Only: `alloc, io, clock, fs, net, async, rng`

## Dependencies
- `std/core` (allow: `pure`)
- `std/alloc` (allow: `alloc`)
- `std/cli` (allow: `alloc`)
- `std/io` (allow: `alloc, io`)
- `std/time` (allow: `clock`)
- `std/async` (allow: `alloc, async`)
- `std/fs` (allow: `alloc, fs`)
- `std/http` (allow: `alloc, net`)
- `std/compress` (allow: `alloc`)
- `std/json` (allow: `alloc`)
- `ext/http` (allow: `alloc, io, clock, fs, net`)
- `ext/brotli` (allow: `alloc`)
- `ext/postgres` (allow: `alloc, clock, fs, net, rng`)

## Limits
- Wasm size: <= 512 KB
- Max fn params: <= 12
- Max fn branches: <= 65
- Max loop depth: <= 4
- Max fn lines: <= 150
- Max file lines: <= 500
- Overflow: checked

## Behavior

### `main(argv: bytes) -> int`
Starts the multi-core HttpArena HTTP/1.1 benchmark server on `0.0.0.0:8080` until signaled.
- Unchecked: `long-running multi-core HttpArena HTTP/1.1 benchmark server entrypoint`
