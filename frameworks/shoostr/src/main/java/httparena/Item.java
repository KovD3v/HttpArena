package httparena;

import java.util.List;

/** One dataset item. */
record Item(
    long id,
    String name,
    String category,
    long price,
    long quantity,
    boolean active,
    List<String> tags,
    Rating rating) {

  record Rating(long score, long count) {}

  PricedItem priced(long multiplier) {
    return new PricedItem(
        id, name, category, price, quantity, active, tags, rating, price * quantity * multiplier);
  }
}
