using System.Diagnostics;

using GenHTTP.Api.Content;
using GenHTTP.Api.Protocol;

using GenHTTP.Modules.Reflection;
using GenHTTP.Modules.Webservices;

namespace genhttp.Tests;

/// <summary>
/// GET /spin/{us}: the costly request of the churn profile. The handler keeps
/// its reactor busy for <c>us</c> microseconds of the monotonic clock, then
/// answers the number.
/// </summary>
/// <remarks>
/// It runs where every other handler runs and neither sleeps nor yields: the
/// profile measures where CPU-heavy requests land, so this one has to cost the
/// CPU it names. GenHTTP reads <c>us</c> with int.Parse in the invariant
/// culture, so /spin/0050 is 50, and answers 400 to what is not a number.
/// </remarks>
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
