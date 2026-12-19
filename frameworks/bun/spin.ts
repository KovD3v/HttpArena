// GET /spin/{us}: churn's costly request. Keeps this process busy for us microseconds
// of the monotonic clock, where every handler runs, then answers us with the given headers.

// Digits only, read in decimal: /spin/0050 is 50. 0 to 1,000,000, a second at most.
const US = /^\d+$/;
const MAX_US = 1_000_000;

export function spin(param: string, headers: Record<string, string>): Response {
    if (!US.test(param) || +param > MAX_US) return new Response(null, { status: 400 });
    const us = +param;
    const end = performance.now() + us / 1000;
    while (performance.now() < end) {}
    return new Response(String(us), { headers });
}
