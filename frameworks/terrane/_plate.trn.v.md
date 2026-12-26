# httparena

Z3-verified Terrane multi-core HTTP/1.1 server implementing the `http-arena/HttpArena` benchmark
profiles on port `8080`:
- `GET /pipeline` (`text/plain` `"ok"`)
- `GET /baseline11?a=..&b=..` and `POST /baseline11?a=..&b=..` (Content-Length & chunked)
- `GET /baseline2?a=..&b=..`
- `GET /json/{count}?m={mult}` (per-request dataset total calculation + on-the-fly `gzip`/`br` compression)
- `POST /echo` (raw & chunked body echo up to `4 MiB`)
- `GET /static/{path}` (traversal-safe fresh disk serving + pre-compressed `.br`/`.gz` negotiation)
- `GET|HEAD|OPTIONS|POST /spec` & `GET|POST /spec/headers` (HttpArena HTTP/1.1 compliance routes)
- `GET /async-db?min=..&max=..&limit=..` & `GET /fortunes` (live PostgreSQL via `ext/postgres` when `DATABASE_URL` is set)

## Permissions
- Only: `alloc, io, clock, fs, net, async, rng`

## Dependencies
- `std` (allow: `alloc, io, clock, fs, net, async, rng`)
- `ext/http` (allow: `alloc, io, clock, fs, net`)
- `ext/brotli` (allow: `alloc`)
- `ext/postgres` (allow: `alloc, clock, fs, net, rng`)

## Entrypoint
- `main`

## Limits
- Wasm size: <= 512 KB
- Max fn params: <= 12
- Max fn branches: <= 65
- Max loop depth: <= 4
- Max fn lines: <= 150
- Max file lines: <= 500
- Overflow: checked
