#!/bin/sh
# Settings read from the container at start: one worker per CPU, and Postgres
# when the runner provides it.
export SOLI_SESSION_SECRET="$(head -c 32 /dev/urandom | base64 -w0)"
if [ -n "$DATABASE_URL" ]; then
  export SOLI_DB_ADAPTER=postgres
  export SOLI_DB_POOL_SIZE="${DATABASE_MAX_CONN:-10}"
fi
if [ -r /certs/server.crt ]; then
  export SOLI_TLS_CERT=/certs/server.crt SOLI_TLS_KEY=/certs/server.key SOLI_TLS_PORT=8081
fi
exec soli serve . --port "${PORT:-8080}" --strict-port --workers "$(nproc)"
