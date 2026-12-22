// How often one network may do something: a fixed window per action and network, kept in
// memory and never written anywhere. It keeps a script from piling votes onto an entry (see
// TierVotes.cs), and is generous enough for an office behind one address. A restart forgets it,
// which is fine for limits of minutes and a day.

public sealed class Limits
{
    // past this many windows, a network without one is refused until the sweep frees some: a
    // flood from many networks fails rather than growing the lambda's memory
    private const int MaxWindows = 50_000;

    private sealed class Window
    {
        public long Start;

        public long Length;

        public int Count;
    }

    private readonly ConcurrentDictionary<string, Window> _windows = new();

    private long _swept = DateTime.UtcNow.Ticks;

    public bool Allow(string action, string network, int max, TimeSpan per)
    {
        var now = DateTime.UtcNow.Ticks;

        Sweep(now);

        var key = action + "|" + network;

        if (!_windows.TryGetValue(key, out var window))
        {
            if (_windows.Count >= MaxWindows)
            {
                return false;
            }

            window = _windows.GetOrAdd(key, _ => new Window { Start = now, Length = per.Ticks });
        }

        lock (window)
        {
            if (now - window.Start >= window.Length)
            {
                window.Start = now;
                window.Count = 0;
            }

            if (window.Count >= max)
            {
                return false;
            }

            window.Count++;

            return true;
        }
    }

    // every ten minutes, forget the windows whose time is up: the next request starts a new one
    private void Sweep(long now)
    {
        var last = Interlocked.Read(ref _swept);

        if (now - last < TimeSpan.TicksPerMinute * 10 || Interlocked.CompareExchange(ref _swept, now, last) != last)
        {
            return;
        }

        foreach (var (key, window) in _windows)
        {
            lock (window)
            {
                if (now - window.Start < window.Length)
                {
                    continue;
                }
            }

            _windows.TryRemove(key, out _);
        }
    }
}

/// <summary>
/// The network a request comes from, for the limits: the IPv4 address, or the first half of an
/// IPv6 address - the /64 a home or a phone gets, whose lower half a device changes at will. The
/// platform hands the lambda the visitor's own address; X-Forwarded-For is whatever the sender
/// wrote, and nothing is keyed to it.
/// </summary>
public static class Networks
{
    public static string Of(IRequest request)
    {
        var address = request.Client.Address;

        if (address == null)
        {
            return "unknown";
        }

        if (address.IsIPv4MappedToIPv6)
        {
            address = address.MapToIPv4();
        }

        var bytes = address.GetAddressBytes();

        return bytes.Length == 16 ? Convert.ToHexStringLower(bytes, 0, 8) : string.Join('.', bytes);
    }
}
