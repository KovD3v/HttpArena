using System.Diagnostics;

using GenHTTP.Api.Content;
using GenHTTP.Api.Protocol;

using GenHTTP.Modules.Reflection;
using GenHTTP.Modules.Webservices;

namespace genhttp.Tests;

// GET /spin/{us}: churn's costly request. Keeps the reactor busy for us microseconds of
// the monotonic clock, where every handler runs, then answers us.
public class Spin
{
    private const int MaxMicros = 1_000_000;

    [ResourceMethod(":us")]
    public int Burn(int us)
    {
        if (us < 0 || us > MaxMicros)
        {
            throw new ProviderException(ResponseStatus.BadRequest, "us is 0 to 1,000,000");
        }

        var end = Stopwatch.GetTimestamp() + us * Stopwatch.Frequency / 1_000_000;
        while (Stopwatch.GetTimestamp() < end) { }

        return us;
    }
}
