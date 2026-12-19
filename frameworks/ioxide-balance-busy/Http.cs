using ioxide;
using ioxide.utils;

namespace IoxideBalance;

internal static class Http
{
    // Every buffer that came is fed to the session and handed back to the ring; what the session answered goes out in
    // one flush. A request asking to close is answered, then the connection ends.
    public static async Task ServeAsync(TcpConnection conn)
    {
        var session = new Session();
        while (true)
        {
            RecvSnapshot snapshot = await conn.ReadAsync();
            while (conn.TryGetItem(snapshot, out SpscRecvRing.Item item))
            {
                if (item.HasBuffer)
                {
                    session.Feed(item.AsSpan());
                    conn.ReturnBuffer(in item);
                }
            }
            if (session.OutLen > 0)
            {
                conn.Write(session.Out.AsSpan(0, session.OutLen));
                session.OutLen = 0;
                await conn.FlushAsync();
            }
            if (session.WantClose || snapshot.IsClosed)
            {
                return;
            }
        }
    }
}
