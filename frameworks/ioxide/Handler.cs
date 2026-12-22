using ioxide;
using ioxide.timer;
using ioxide.file;
using ioxide.pg;
using ioxide.tls;
using ioxide.http2;
using ioxide.utils;

namespace IoxideArena;

internal static class Handler
{
    private static Config _config = null!;
    private static int _slab = 16 * 1024;
    private static Dataset _dataSet = Dataset.Empty;
    private static StaticAssets? _staticAssets;
    private static Precompressed? _precompressed;
    private static bool _hasPg;

    public static void Init(Config config, Dataset ds, StaticAssets? assets, Precompressed? precompressed)
    {
        _config = config;
        _slab = config.Server.Tcp!.WriteSlabSize;
        _dataSet = ds;
        _staticAssets = assets;
        _precompressed = precompressed;
        _hasPg = config.Pg != null;
    }

    public static async Task HandleAsync(TcpConnection conn)
    {
        Reactor reactor = conn.Reactor;

        if (_config.Tls && conn.ListenerPort == _config.H2Port)
        {
            await ServeH2Async(conn);
            return;
        }

        var httpSession = new HttpSession(_dataSet, _staticAssets, _precompressed);
        PgPool? pool = _hasPg ? reactor.GetService<PgPool>() : null;
        PgRowHandler rowSink = httpSession.AppendDbRow;   // async-db rows
        TlsSession? tls = null;

        try
        {
            if (_config.Tls && conn.ListenerPort == _config.TlsPort)
            {
                // Handshake over the ring, then kTLS TX: the session's writes below go into the
                // slab as plaintext and the kernel produces the records. The client's first
                // request can ride in with its Finished flight, so feed it before the loop parks
                // on a read.
                tls = await reactor.GetService<TlsService>().AcceptAsync(conn);
                httpSession.Feed(tls.DrainPlaintext());
            }

            // Send-first: respond to whatever is already parsed (a request bundled
            // with the TLS handshake, or a prior read) before parking on the next
            // read. A read-first loop would deadlock on the bundled-request case.
            while (true)
            {
                // The async profile's wait, on ioxide.timer: the deadline goes to the
                // kernel with the submission, so it completes on this reactor with the
                // connection's state still warm and the reactor free for everything else
                // it owns meanwhile, which is the whole measurement. One timer per
                // connection, re-armed per request - a connection only ever waits once
                // at a time, because the handler awaits before it reads again.
                while (httpSession.PendingDelay)
                {
                    httpSession.PendingDelay = false;
                    await (httpSession.Timer ??= new RingTimer(reactor)).DelayAsync(httpSession.PendingDelayMs);
                    httpSession.CompleteDelay();
                    httpSession.ResumeFeed();
                }

                // /async-db parks the parser: run the query (inline on this reactor's
                // ring via ioxide.pg), stream rows into Out, then resume the carry -
                // pipelined requests behind it are served in order.
                while (httpSession.PendingDb)
                {
                    httpSession.PendingDb = false;
                    if (pool != null)
                    {
                        httpSession.BeginDbResponse();
                        await pool.QueryRowsAsync(httpSession.PendingDbSql(), rowSink);
                        httpSession.EndDbResponse();
                    }
                    else
                    {
                        httpSession.WriteDbUnavailable();
                    }

                    if (httpSession.PendingDbClose) httpSession.WantClose = true;
                    else httpSession.ResumeFeed();
                }

                // Baked static responses go straight to the wire (not through Out) - no extra copy,
                // and Out never grows to the largest asset, so per-connection memory stays flat
                // under load. Sent before Out, which preserves order (Direct is only set when it was
                // the first response of the batch).
                if (httpSession.HasDirect)
                {
                    int dsent = 0;
                    while (dsent < httpSession.DirectLen)
                    {
                        int dchunk = Math.Min(httpSession.DirectLen - dsent, _slab);
                        WriteDirect(conn, tls, httpSession, dsent, dchunk);
                        await conn.FlushAsync();
                        dsent += dchunk;
                    }
                    httpSession.ClearDirect();
                }

                int sent = 0;
                while (sent < httpSession.OutLen)
                {
                    int chunk = Math.Min(httpSession.OutLen - sent, _slab);
                    Write(conn, tls, httpSession.Out.AsSpan(sent, chunk));

                    // The static header is the tail of Out, so the file goes into the slab right
                    // behind it and header + body leave in ONE flush - no reader buffer and no
                    // copy of the body, which is the whole point of ReadFileAsync. The slab grows
                    // to fit; ioxide.file only hands out a descriptor and a length.
                    if (sent + chunk == httpSession.OutLen && httpSession.PendingStaticFd != 0)
                    {
                        if (tls is { KernelTx: false })
                        {
                            // A client that half-closed with its handshake: the kernel does not
                            // encrypt here, so a file read into the slab would leave in the clear,
                            // and ioxide ends the connection before a read off the ring is back.
                            Write(conn, tls, File.ReadAllBytes(httpSession.PendingStaticPath));
                        }
                        else
                        {
                            int n = await conn.ReadFileAsync(httpSession.PendingStaticFd,
                                                             (int)httpSession.PendingStaticLen, fileOffset: 0);
                            conn.AdvanceWrite(n);
                        }
                        httpSession.ReleaseStatic();
                        if (httpSession.PendingStaticClose) httpSession.WantClose = true;
                    }

                    await conn.FlushAsync();
                    sent += chunk;
                }
                httpSession.OutLen = 0;
                httpSession.ReleaseStatic();

                if (httpSession.WantClose || (tls?.Closed ?? false))
                {
                    // Connection: close is an HTTP decision, so honouring it is this entry's job -
                    // and returning is all it takes: ioxide sends the FIN when the handler ends.
                    // TLS wants a close_notify ahead of it, which only the session can write.
                    tls?.ShutdownWrite();
                    return;
                }

                RecvSnapshot snap = await conn.ReadAsync();
                FeedSlices(httpSession, conn, tls, snap);
                if (snap.IsClosed)
                {
                    httpSession.WantClose = true;
                }
            }
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"[{Thread.CurrentThread.Name}] http handler crash fd={conn.ClientFd}: {ex}");
        }
        finally
        {
            httpSession.ReleaseStatic();
            tls?.Dispose();
        }
    }

    // Copy one slab-sized slice of the direct (baked static) response into the connection's write
    // slab - managed precompressed buffer or native identity response. Kept in a sync unsafe helper
    // so the native pointer never crosses an await in the async handler.
    private static unsafe void WriteDirect(TcpConnection conn, TlsSession? tls, HttpSession s, int off, int len)
    {
        if (s.DirectBytes != null)
        {
            Write(conn, tls, s.DirectBytes.AsSpan(off, len));
        }
        else
        {
            Write(conn, tls, new ReadOnlySpan<byte>((void*)(s.DirectPtr + off), len));
        }
    }

    // Every response byte goes through here. TlsSession.Write is right whichever way the handshake
    // ended: plaintext into the slab when the kernel makes the records, ciphertext when it does not.
    private static void Write(TcpConnection conn, TlsSession? tls, ReadOnlySpan<byte> bytes)
    {
        if (tls is null) conn.Write(bytes);
        else             tls.Write(conn, bytes);
    }

    private static async Task ServeH2Async(TcpConnection conn)
    {
        TlsSession? session = null;
        try
        {
            session = await conn.Reactor.GetService<H2Tls>().Service.AcceptAsync(conn);
            await using var pipe = new TlsConnectionDualPipe(conn, session, ownsSession: false);
            await new Http2Connection(pipe, _config.Http2).RunAsync(Multiplexed.RouteH2);
        }
        catch
        {
            // probe / handshake fault
        }
        finally
        {
            session?.Dispose();
        }
    }

    private static unsafe void FeedSlices(HttpSession s, TcpConnection conn, TlsSession? tls, in RecvSnapshot snap)
    {
        while (conn.TryGetItem(snap, out SpscRecvRing.Item item))
        {
            if (!item.HasBuffer)
            {
                continue;
            }
            if (tls != null)
            {
                s.Feed(tls.Decrypt(item.Ptr, item.Len));
            }
            else
            {
                s.Feed(item.AsSpan());
            }
            
            conn.ReturnBuffer(in item);
        }
    }
}