// GET /spin/{us}: the costly request of the churn profile. The handler keeps this
// process busy for us microseconds of the monotonic clock, then answers the number.
// It runs where every other handler runs and neither sleeps nor yields: the profile
// measures where CPU-heavy requests land, so this one has to cost the CPU it names.

const TEXT = { "content-type": "text/plain", "server": "bun" };

// Digits only, read in decimal: /spin/0050 is 50. 0 to 1,000,000, a second at most.
const US = /^\d+$/;
const MAX_US = 1_000_000;

export function spin(param: string): Response {
    if (!US.test(param) || +param > MAX_US) return new Response(null, { status: 400 });
    const us = +param;
    const end = performance.now() + us / 1000;
    while (performance.now() < end) {}
    return new Response(String(us), { headers: TEXT });
}
