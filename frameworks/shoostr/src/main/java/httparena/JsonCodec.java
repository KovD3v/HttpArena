package httparena;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import io.github.suppierk.shoostr.Codec;
import io.github.suppierk.shoostr.http.exceptions.BadRequestException;
import java.io.IOException;

/** Connects Shoostr's object bodies to Jackson, as its JSON guide shows. */
final class JsonCodec implements Codec {
  private final ObjectMapper mapper =
      new ObjectMapper().enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS);

  @Override
  public <T> T read(byte[] source, Class<T> type) throws IOException {
    try {
      var value = mapper.readValue(source, type);
      // Jackson reads an empty body as a missing node rather than failing.
      if (value == null || value instanceof JsonNode node && node.isMissingNode()) {
        throw new BadRequestException("JSON value is required");
      }

      return value;
    } catch (JsonProcessingException failure) {
      throw new BadRequestException("Invalid JSON input", failure);
    }
  }

  @Override
  public byte[] write(Object value) throws IOException {
    return mapper.writeValueAsBytes(value);
  }
}
