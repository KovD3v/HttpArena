# SimpleW

SimpleW is Modern Web Server for .NET. Designed for Simplicity. Built for Speed.

## Stack

- **Language:** C# / .NET 11
- **Framework:** SimpleW
- **Engine:** SimpleW
- **Build:** Framework-dependent publish, `runtime:11.0`

## Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/pipeline` | GET | Returns `ok` (plain text) |
| `/baseline11` | GET | Sums query parameter values |
| `/baseline11` | POST | Sums query parameters + request body |
| `/baseline2` | GET | Sums query parameter values (HTTP/2 variant) |
| `/json/{count}?m=N` | GET | Processes the first `count` dataset items and computes `total = price * quantity * N` |
| `/async-db?min=X&max=Y&limit=N` | GET | Postgres range query with JSON response |
| `/crud/items` | GET/POST | Paginated list and create endpoint for the CRUD profile |
| `/crud/items/{id}` | GET/PUT | Cached read and cache-invalidating update endpoint |
| `/echo` | POST | Returns the request body back verbatim |
| `/static/{filename}` | GET | Serves static files read from disk with MIME types |
| `/ws` | WS | Echo websocket endpoint |

## Notes

- Plain HTTP listens on `8080`.
- Static files are answered from the `.br`/`.gz` files next to them. On .NET 11, SimpleW 26.2 prefers zstd when a
  client offers it at the same weight; there are no `.zst` files and the mount is read-only, so such a client
  gets the file uncompressed.
- If `/certs/server.crt` and `/certs/server.key` are mounted, HTTPS for `json-tls` and `static-tls` listens on `8081`.
