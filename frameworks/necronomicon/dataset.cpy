*> dataset.cpy - the dataset, parsed once before the workers start, and what
*> the /json/{count} handler needs of it. EXTERNAL: one copy, shared by name.
01 DATASET-DOC EXTERNAL.
   COPY "nec-json.cpy".
01 DATASET-INFO EXTERNAL.
   05 DS-ITEM-COUNT        BINARY-LONG.
   05 DS-RESPONSE          BINARY-LONG.     *> {"items": [...], "count": n}
   05 DS-ITEMS             BINARY-LONG.     *> its array: the dataset's first n items
   05 DS-COUNT             BINARY-LONG.     *> its count
   05 DS-ITEM OCCURS 64.
      10 DS-PRICE          BINARY-LONG.     *> an item's nodes: price, quantity, and
      10 DS-QUANTITY       BINARY-LONG.     *> the total each request sets
      10 DS-TOTAL          BINARY-LONG.
