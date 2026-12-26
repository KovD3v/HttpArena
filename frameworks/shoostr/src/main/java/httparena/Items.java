package httparena;

import java.util.List;

/** The answer of {@code GET /json/{count}}. */
record Items(List<PricedItem> items, int count) {}
