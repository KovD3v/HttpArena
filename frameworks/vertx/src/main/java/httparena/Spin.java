package httparena;

import io.vertx.ext.web.Router;
import io.vertx.ext.web.RoutingContext;

/**
 * GET /spin/{us}: the costly request of the churn profile. The handler keeps its event loop
 * busy for us microseconds of the monotonic clock (System.nanoTime()), then answers the number.
 * It runs on the event loop, where every other handler runs, never through executeBlocking or
 * a worker, and neither sleeps nor yields: the profile measures where CPU-heavy requests land,
 * so this one has to cost the CPU it names.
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
