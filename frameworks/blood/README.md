# blood

An HTTP/1.1 server for HttpArena written in [Blood](https://github.com/anomalyco/blood) 0.0.22.

- **Type:** engine. The event loop is this entry's own code, not a framework used by others.
- **Loop:** one worker per CPU. Each has its own `SO_REUSEPORT` listeners on 8080 (cleartext) and
  8081 (TLS 1.3), an io_uring, and a timer wheel for `/delay/{ms}`. Workers share nothing.
- **Delays:** a turn answers at most 16 delays that have ended. The delay of a request that arrives
  meanwhile starts only when the turn is over, so a long turn would make it late.
- **System calls:** accepting and receiving are asked for once per listener and connection. A turn
  of the loop answers everything that has arrived and sends all of it with the one call that waits
  for more. A turn with a single response sends it directly, which is cheaper.
- **Waiting:** a worker sleeps in the kernel when there is nothing to do. One that spent over three
  quarters of its last 64 turns on work watches its ring for up to 100 microseconds first, because
  under such a load falling asleep and being woken cost both sides more. An idle server uses no CPU.
- **New TLS connections:** a handshake costs a signature, far more than a request. New handshakes
  wait in a queue behind connections that are open or already signed, and at least one runs each
  turn of the loop, so a burst of them does not hold up requests.
- **Memory:** read, response and TLS buffers belong to the worker. A connection has a buffer of its
  own only while a request is incomplete or a response is unsent. The kernel receives into 4 shared
  buffers of 32 KB, and into twice as many each time it runs out, up to 64. Connections it had none
  for wait in a queue.
- **Per request:** every response is parsed, computed, serialised and compressed when it is asked
  for. The dataset is held as parsed values. Only the `Date` header line is reused, for one second.
- **`POST /json`:** one pass over the body with a parser written for this entry
  (`Turner` in `app/src/app.blood`). Each key, string and number is read into its value and written
  again from that value; no request bytes are kept as JSON text. An array's elements are written as
  they arrive, then moved into the asked order when the array ends.
- **Compression:** gzip level 2 from Blood's standard library.

## Departures from stock Blood

1. **Three patches to the `tls` package**, in `patches/`:
   - `01-self-signed-server-certificate.patch`: stock Blood refuses a server certificate with the
     `cA` flag set, and the benchmark's self-signed certificate has it. The patch lets a server
     present such a certificate. Client-side verification is unchanged and still refuses it.
   - `02-open-in-place.patch`: decrypts records straight from the buffer they arrived in,
     without collecting them in another one first.
   - `03-faster-rsa-2048-signature.patch`: signs with an RSA-2048 key in about a third of the time.
     It works on the two 1024-bit primes with 16-word arithmetic and 5-bit windows. As in the stock
     code, the message and the exponents are blinded, table reads touch every entry, and a signature
     is checked against the public key before it leaves. Other keys use the stock code.
2. **Direct system calls.** The loop calls `io_uring_setup`, `io_uring_enter`, `io_uring_register`,
   `send`, `shutdown`, `close`, `setsockopt`, `unshare` and `clock_gettime` through Blood's
   `extern service`, instead of the standard library's networking. Its `std.sys.Uring` copies every receive once more
   and accepts one connection at a time. The ring needs Linux 6.1. Each worker thread has a
   descriptor table of its own (`unshare`), so opening and closing connections does not contend for
   one lock. The listeners set `TCP_NODELAY`, which their connections inherit.

`vendor.sh` fetches the `http`, `schedule` and `tls` packages at the v0.0.22 commit and applies the
patches. The compiler is the v0.0.22 release, checked by SHA-256.

## Running the x86-64 image on an Apple-silicon Mac

Docker's Rosetta emulation makes the release build refuse the RSA key (`UnsupportedKey`). The same
binary loads it and passes under QEMU, so use the arm64 image there.
