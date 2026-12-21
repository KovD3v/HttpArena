using System.Net;
using System.Security.Authentication;

using genhttp;
using genhttp.Infrastructure;

using GenHTTP.Api.Infrastructure;

using GenHTTP.Engine.Ioxide;

using ioxide;
using Microsoft.Extensions.Logging.Abstractions;

// Reactor count follows the available CPUs (api-4 / api-16 control this via cpuset pinning);
// override with IOXIDE_REACTORS.
var reactors = int.TryParse(Environment.GetEnvironmentVariable("IOXIDE_REACTORS"), out var rc) ? rc : Environment.ProcessorCount;

// Postgres (async-db / crud) is per-reactor: its pool is opened on each reactor's own thread.
Postgres.Configure(reactors);

// Bench only (MDA2AV/ioxide#797): ACCEPT_BALANCE, set in the Dockerfile, turns accept balancing on (1) or
// leaves it off (0) in the same build, and every reactor is kept so that the sockets handed on can be logged.
var acceptBalance = Environment.GetEnvironmentVariable("ACCEPT_BALANCE") != "0";
// MAX_CONNECTION_AGE_MS (MDA2AV/ioxide#798): the age past which a connection's next request is its last; 0 = none.
var maxConnectionAgeMs = int.Parse(Environment.GetEnvironmentVariable("MAX_CONNECTION_AGE_MS") ?? "0");
var started = new List<Reactor>();

Action<Reactor> onReactorStart = reactor =>
{
    lock (started) started.Add(reactor);
    if (Postgres.Enabled) Postgres.Start(reactor);
};

Console.WriteLine($"[accept-balance] {(acceptBalance ? "on" : "off")}, {reactors} reactors, max connection age {maxConnectionAgeMs} ms, min lifetime 0 ms");

// Every 30 s, while sockets are being handed on: how many so far, and how many reactors handed any.
long lastForwarded = 0;
using var forwardLog = new System.Threading.Timer(_ =>
{
    long total = 0; int handing = 0, count;
    lock (started)
    {
        count = started.Count;
        foreach (var r in started)
        {
            var n = r.AcceptsForwarded;
            total += n;
            if (n > 0) handing++;
        }
    }
    if (total == lastForwarded) return;
    Console.WriteLine($"[accept-balance] {total} sockets handed on (+{total - lastForwarded} in 30 s), by {handing} of {count} reactors");
    lastForwarded = total;
}, null, TimeSpan.FromSeconds(30), TimeSpan.FromSeconds(30));

// The engine buffers a whole response in one write slab; static assets can exceed the 16 KB default.
// Size the slab above the largest asset (plus GenHTTP's 64 KB file-copy buffer) - only when static is
// mounted, so the high-connection profiles keep the small per-connection buffer.
int? writeSlab = null;
var staticRoot = Environment.GetEnvironmentVariable("IOXIDE_STATIC") ?? "/data/static";
if (Directory.Exists(staticRoot))
{
    long largest = 0;
    foreach (var file in Directory.EnumerateFiles(staticRoot, "*", SearchOption.AllDirectories))
    {
        largest = Math.Max(largest, new FileInfo(file).Length);
    }
    writeSlab = (int)largest + 128 * 1024;
}

// The harness mounts a certificate pair; without it only the plaintext listeners come up.
// kTLS derives its keys from one TLS 1.3 ciphersuite, so it pins the floor to 1.3 as well.
var kernelTls = true;
var tlsFloor = kernelTls ? SslProtocols.Tls13 : SslProtocols.Tls12 | SslProtocols.Tls13;

var certPath = Environment.GetEnvironmentVariable("TLS_CERT") ?? "/certs/server.crt";
var keyPath = Environment.GetEnvironmentVariable("TLS_KEY") ?? "/certs/server.key";
var hasCert = File.Exists(certPath) && File.Exists(keyPath);

var options = new EngineOptions
{
    Reactor = new ReactorOptions
    {
        ReactorCount = reactors,

        // RecvSlots and RecvBufferSize are left at the engine's defaults on purpose. A parked
        // request keeps its recv buffer - the engine parses headers zero-copy out of it - so the
        // slot count is really a ceiling on requests in flight, not just a buffer count. This entry
        // used to pin it at 256, carried over from the old BufferRingEntries setting, and the async
        // profile paid for it: holding 32000 connections on a 10ms wait, the server flat-lined at
        // slots x reactors in flight however many connections were offered, stretching the wait
        // rather than serving more. Measured at 12000 connections, 16 reactors:
        //
        //     256 slots    385,584 rps   wait stretched to 30.8ms
        //    4096 slots    934,065 rps   wait held at 10.1ms
    },
    Tcp = new TcpTransportOptions
    {
        WriteSlabSize = writeSlab ?? new TcpTransportOptions().WriteSlabSize,

        // Kernel TLS on the way out, which is what this entry measured before the engine made it
        // opt-in: ioxide.tls used to default it on, so json-tls has always been kTLS TX with
        // OpenSSL still decrypting inbound. It needs the Linux tls module - without it every
        // handshake on a secure port fails - so IOXIDE_KTLS=0 turns it off.
        //
        //     cat /proc/sys/net/ipv4/tcp_available_ulp   # wanted: tls
        TxKernelTls = kernelTls,

        // A client that sends nothing for 30 s, between requests or within one, is let go: churn's sessions
        // pause between requests, and its rules keep an idle connection at least that long. One that stops
        // reading once a flush has waited 10 s is let go too. The held-connection profiles send every 4 s.
        ReadTimeoutMs = 30_000,
        SendTimeoutMs = 10_000,

        // A busy reactor hands the sockets it accepts to less busy ones, with ioxide#797's defaults but one. ioxide#799
        // removed Rebalance, which moved connections that were already placed.
        //
        // MinLifetimeMs 0: by default (4 s) no reactor hands anything on while the server's connections live under 4 s
        // on average, and with MaxConnectionAgeMs at 5 or 10 ms they live milliseconds. Left at 4 s, the first run of
        // these two handed on no socket at all: every reconnect stayed where the kernel's hash put it.
        AcceptBalance = acceptBalance ? new AcceptBalanceOptions { MinLifetimeMs = 0 } : null,

        // A connection's request at this age or past it is its last, answered with Connection: close (ioxide#798):
        // the client comes back on a new connection, which accept balancing places afresh.
        MaxConnectionAgeMs = maxConnectionAgeMs,
    },
};

// Compression is attached per route in Project.cs, not to the host.
var host = Host.Create(onReactorStart: onReactorStart, options: options)
               .Logging(NullLoggerFactory.Instance, false)
               .Handler(Project.Create());

//   :8080  HTTP/1.1 plaintext          baseline, pipelined, limited-conn, async, json-comp, async-db, ws
//   :8082  HTTP/1.1 + HTTP/2 cleartext baseline-h2c, json-h2c - the preface decides which
host.Bind(IPAddress.Any, 8080, HttpProtocols.Http1);
host.Bind(IPAddress.Any, 8082, HttpProtocols.Http1AndHttp2);

if (hasCert)
{
    // The engine terminates TLS itself now, in OpenSSL, so the certificate is named as files -
    // which is also the only form HTTP/3 takes, ngtcp2 loading PEM by path.
    var certificate = new FileCertificateProvider(certPath, keyPath);

    //   :8081  HTTP/1.1 over TLS                 json-tls, static-tls, 8gbit
    //   :8443  HTTP/1.1 + HTTP/2 over TCP,       baseline-h2, static-h2 (ALPN picks h2)
    //          and HTTP/3 over QUIC on the       baseline-h3, static-h3
    //          same port number
    host.Bind(IPAddress.Any, 8081, certificate, sslProtocols: tlsFloor, httpProtocols: HttpProtocols.Http1);
    host.Bind(IPAddress.Any, 8443, certificate, sslProtocols: tlsFloor, httpProtocols: HttpProtocols.All);
}

await host.RunAsync();
