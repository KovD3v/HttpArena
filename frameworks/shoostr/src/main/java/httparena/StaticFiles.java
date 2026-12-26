package httparena;

import io.github.suppierk.shoostr.Request;
import io.github.suppierk.shoostr.Response;
import io.github.suppierk.shoostr.http.exceptions.NotFoundException;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.InvalidPathException;
import java.nio.file.Path;
import java.util.Objects;
import org.eclipse.jetty.http.MimeTypes;

/**
 * Serves {@code /static/{name}} from disk on every request. The {@code .br} or {@code .gz} file
 * next to the original is sent as is when the client accepts it.
 */
final class StaticFiles {
  private static final Path DIRECTORY = Path.of("/data/static");

  private StaticFiles() {}

  static void serve(Request request, Response response) throws IOException {
    var file = resolve(request.pathParam("name").orElseThrow());
    var name = file.getFileName().toString();
    var accepted = String.join(",", request.headers("Accept-Encoding"));
    var brotli = file.resolveSibling(name + ".br");
    var gzip = file.resolveSibling(name + ".gz");

    response.setHeader("Vary", "Accept-Encoding");
    if (accepted.contains("br") && Files.isRegularFile(brotli)) {
      response.setHeader("Content-Encoding", "br");
      file = brotli;
    } else if (accepted.contains("gzip") && Files.isRegularFile(gzip)) {
      response.setHeader("Content-Encoding", "gzip");
      file = gzip;
    }

    response.file(file, contentType(name));
  }

  /** Accepts only the name of a regular file directly inside the directory. */
  private static Path resolve(String name) {
    try {
      var file = DIRECTORY.resolve(name).normalize();
      if (DIRECTORY.equals(file.getParent()) && Files.isRegularFile(file)) {
        return file;
      }
    } catch (InvalidPathException failure) {
      throw new NotFoundException();
    }

    throw new NotFoundException();
  }

  private static String contentType(String name) {
    return Objects.requireNonNullElse(
        MimeTypes.DEFAULTS.getMimeByExtension(name), "application/octet-stream");
  }
}
