using System.Diagnostics;
using System.Globalization;

// GET /spin/{us}: the costly request of the churn profile. The handler keeps its
// thread busy for us microseconds of the monotonic clock, then answers the
// number. It runs where every other handler runs and neither sleeps nor yields:
// the profile measures where CPU-heavy requests land, so this one has to cost the
// CPU it names.
//
// us is bound as text and parsed here, digits only and in decimal (/spin/0050 is
// 50). A route constraint such as {us:int:range(0,1000000)} would turn anything
// else into a 404; it has to be a 400.
static class SpinHandler
{
    private const int MaxMicros = 1_000_000;

    public static IResult Spin(string us)
    {
        if (!int.TryParse(us, NumberStyles.None, CultureInfo.InvariantCulture, out var micros) || micros > MaxMicros)
        {
            return Results.BadRequest();
        }

        var end = Stopwatch.GetTimestamp() + micros * Stopwatch.Frequency / 1_000_000;
        while (Stopwatch.GetTimestamp() < end) { }

        return Results.Text(micros.ToString(CultureInfo.InvariantCulture), "text/plain");
    }
}
