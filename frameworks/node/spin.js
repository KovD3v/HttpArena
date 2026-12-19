'use strict';

// GET /spin/{us}: churn's costly request. Keeps this worker busy for us microseconds of
// the monotonic clock, where every handler runs, then answers us through send (sendText).

// Digits only, read in decimal: /spin/0050 is 50. 0 to 1,000,000, a second at most.
const US = /^\d+$/;
const MAX_US = 1000000;

module.exports = function spin(res, param, send) {
    if (!US.test(param) || +param > MAX_US) {
        res.writeHead(400, { 'content-length': 0, 'server': 'node' });
        return res.end();
    }
    const us = +param;
    const end = performance.now() + us / 1000;
    while (performance.now() < end) {}
    send(res, String(us));
};
