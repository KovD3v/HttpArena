'use strict';

// GET /spin/{us}: the costly request of the churn profile. The handler keeps this
// worker busy for us microseconds of the monotonic clock, then answers the number.
// It runs where every other handler runs and neither sleeps nor yields: the profile
// measures where CPU-heavy requests land, so this one has to cost the CPU it names.

// Digits only, read in decimal: /spin/0050 is 50. 0 to 1,000,000, a second at most.
const US = /^\d+$/;
const MAX_US = 1000000;

module.exports = function spin(res, param) {
    if (!US.test(param) || +param > MAX_US) {
        res.writeHead(400, { 'content-length': 0, 'server': 'node' });
        return res.end();
    }
    const us = +param;
    const end = performance.now() + us / 1000;
    while (performance.now() < end) {}
    const body = String(us);
    res.writeHead(200, { 'content-type': 'text/plain', 'content-length': body.length, 'server': 'node' });
    res.end(body);
};
