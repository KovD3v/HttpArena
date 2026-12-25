# blood

An HTTP/1.1 server for HttpArena written in [Blood](https://github.com/anomalyco/blood) 0.0.22.

- **Type:** engine. The event loop is this entry's own code, not a framework used by others.
- **Loop:** one worker per CPU. Each has its own `SO_REUSEPORT` listeners on 8080 (cleartext) and
  8081 (TLS 1.3), an edge-triggered epoll set, and a timer wheel for `/delay/{ms}`. Workers share
  nothing.
- **New TLS connections:** a handshake costs a signature, far more than a request. New handshakes
  wait in a queue behind connections that are open or already signed, and at least one runs each
  turn of the loop, so a burst of them does not hold up requests.
- **Memory:** read, response and TLS buffers belong to the worker. A connection has a buffer of its
  own only while a request is incomplete or a response is unsent.
- **Per request:** every response is parsed, computed, serialised and compressed when it is asked
  for. The dataset is held as parsed values. Only the `Date` header line is reused, for one second.
- **`POST /json`:** one pass over the body with a parser written for this entry
  (`Turner` in `app/src/app.blood`). Each key, string and number is read into its value and written
  again from that value; no request bytes are kept as JSON text. An array's elements are written as
  they arrive, then moved into the asked order when the array ends.
- **Compression:** gzip level 2 from Blood's standard library.

## Departures from stock Blood

1. **One patch to the `tls` package**, `patches/01-self-signed-server-certificate.patch`. Stock
   Blood refuses a server certificate with the `cA` flag set, and the benchmark's self-signed
   certificate has it. The patch lets a server present such a certificate. Client-side
   verification is unchanged and still refuses it.
2. **Direct system calls.** The loop calls `epoll`, `accept4`, `recv`, `send` and `close` through
   Blood's `extern service`, instead of the standard library's networking. Timeouts use
   `epoll_pwait2`, and `epoll_pwait` on kernels before 5.11.

`vendor.sh` fetches the `http`, `schedule` and `tls` packages at the v0.0.22 commit and applies the
patch. The compiler is the v0.0.22 release, checked by SHA-256.

## Running the x86-64 image on an Apple-silicon Mac

Docker's Rosetta emulation makes the release build refuse the RSA key (`UnsupportedKey`). The same
binary loads it and passes under QEMU, so use the arm64 image there.
