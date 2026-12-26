package httparena;

import java.util.List;

/** A dataset item with the total computed for one request. */
record PricedItem(
    long id,
    String name,
    String category,
    long price,
    long quantity,
    boolean active,
    List<String> tags,
    Item.Rating rating,
    long total) {}
