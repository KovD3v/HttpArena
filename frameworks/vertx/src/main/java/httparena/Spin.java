package httparena;

import io.vertx.ext.web.Router;
import io.vertx.ext.web.RoutingContext;

/**
 * GET /spin/{us}: churn's costly request. Keeps the event loop busy for us microseconds of the
 * monotonic clock, where every handler runs (never executeBlocking or a worker), then answers us.
 */
final class Spin {

    /** The longest spin a request may ask for: one second. */
    private static final int MAX_US = 1_000_000;

    private Spin() {}

    static void route(Router router) {
        router.get("/spin/:us").handler(Spin::spin);
    }

    // Integer.parseInt reads us in decimal, so /spin/0050 is 50. Anything that is not a number
    // from 0 to 1,000,000 gets a 400.
    private static void spin(RoutingContext ctx) {
        int us;
        try {
            us = Integer.parseInt(ctx.pathParam("us"));
        } catch (NumberFormatException e) {
            us = -1;
        }
        if (us < 0 || us > MAX_US) {
            ctx.response().setStatusCode(400).end();
            return;
        }
        long end = System.nanoTime() + us * 1_000L;
        while (System.nanoTime() - end < 0) {
        }
        ctx.response().putHeader("content-type", "text/plain").end(Integer.toString(us));
    }
}
