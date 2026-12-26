package httparena;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.ArrayNode;
import io.github.suppierk.shoostr.Request;
import io.github.suppierk.shoostr.Response;
import io.github.suppierk.shoostr.Shoostr;
import io.github.suppierk.shoostr.WebSocketConnection;
import io.github.suppierk.shoostr.http.MediaType;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** The benchmark's endpoints. */
final class Endpoints {
  private final JsonCodec codec;
  private final List<Item> dataset;

  // Only /delay waits, so only /delay runs on virtual threads. It lives as long as the process.
  private final ExecutorService waiting = Executors.newVirtualThreadPerTaskExecutor();

  Endpoints(JsonCodec codec, List<Item> dataset) {
    this.codec = codec;
    this.dataset = dataset;
  }

  Shoostr register(Shoostr app) {
    return app
        .exception(
            NumberFormatException.class,
            (failure, request, response) -> response.status(400).text("Expected a whole number"))
        .codec(codec)
        .routes(routes -> routes
            .get("/json/{count}", this::items)
            .post("/json", Endpoints::reorder))
        .routes(routes -> routes
            .get("/baseline11", Endpoints::sum)
            .post("/baseline11", Endpoints::sumWithBody)
            .get("/baseline2", Endpoints::sum)
            .get("/delay/{ms}", waiting, Endpoints::delay)
            .post("/echo", Endpoints::echo)
            .get("/static/{name}", StaticFiles::serve)
            .head("/static/{name}", StaticFiles::serve)
            .websocket("/ws", socket -> socket
                .onText(WebSocketConnection::send)
                .onBinary(WebSocketConnection::send)));
  }

  private static void sum(Request request, Response response) {
    response.text(Long.toString(querySum(request)));
  }

  private static void sumWithBody(Request request, Response response) throws Exception {
    var body = Long.parseLong(request.bodyText().strip());
    response.text(Long.toString(querySum(request) + body));
  }

  private static long querySum(Request request) {
    return queryNumber(request, "a", 0) + queryNumber(request, "b", 0);
  }

  private static long queryNumber(Request request, String name, long fallback) {
    return request.queryParam(name).map(Long::parseLong).orElse(fallback);
  }

  private static void delay(Request request, Response response) throws InterruptedException {
    var millis = Long.parseLong(request.pathParam("ms").orElseThrow());
    if (millis > 0) {
      Thread.sleep(millis);
    }

    response.text(Long.toString(millis));
  }

  private static void echo(Request request, Response response) throws Exception {
    response.body(MediaType.APPLICATION_OCTET_STREAM, request.bodyBytes());
  }

  private void items(Request.Typed request, Response.Typed response) throws Exception {
    var requested = Integer.parseInt(request.pathParam("count").orElseThrow());
    var multiplier = queryNumber(request, "m", 1);
    var items = dataset.stream()
        .limit(Math.max(requested, 0))
        .map(item -> item.priced(multiplier))
        .toList();

    response.body(MediaType.APPLICATION_JSON, new Items(items, items.size()));
  }

  private static void reorder(Request.Typed request, Response.Typed response) throws Exception {
    var shift = Math.toIntExact(queryNumber(request, "k", 0));
    var document = request.body(JsonNode.class);
    reorder(document, shift);

    response.body(MediaType.APPLICATION_JSON, document);
  }

  /** Reverses every array in the document, then rotates it right by {@code shift} places. */
  private static void reorder(JsonNode node, int shift) {
    for (var child : node) {
      reorder(child, shift);
    }

    if (node instanceof ArrayNode array && array.size() > 1) {
      // The same as reversing the first `split` elements and the rest separately.
      var split = Math.floorMod(shift, array.size());
      reverse(array, 0, split - 1);
      reverse(array, split, array.size() - 1);
    }
  }

  private static void reverse(ArrayNode array, int first, int last) {
    for (int left = first, right = last; left < right; left++, right--) {
      array.set(right, array.set(left, array.get(right)));
    }
  }
}
