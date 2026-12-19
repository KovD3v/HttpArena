using System.Diagnostics;

// GET /spin/{us}: churn's costly request. Keeps the thread busy for us microseconds of
// the monotonic clock, where every handler runs; the route takes us from 0 to 1,000,000.
static class SpinHandler
{
    public static string Spin(int us)
    {
        var end = Stopwatch.GetTimestamp() + us * Stopwatch.Frequency / 1_000_000;
        while (Stopwatch.GetTimestamp() < end) { }
        return us.ToString();
    }
}
