>>SOURCE FORMAT FREE
*> HttpArena's HTTP/1.1 profiles, on Necronomicon: the routes, and a handler for
*> each. The framework does the rest - workers, connections, HTTP/1.1, routing,
*> parameters, TLS, gzip, timers, JSON.
IDENTIFICATION DIVISION.
PROGRAM-ID. arena.
DATA DIVISION.
WORKING-STORAGE SECTION.
01 TLS-PORT                BINARY-LONG VALUE 8081.
01 GZIP-LEVEL              BINARY-LONG VALUE 1.
01 CERT-PATH               PIC X(18) VALUE Z"/certs/server.crt".
01 DATA-PATH               PIC X(19) VALUE Z"/data/dataset.json".
01 READABLE                BINARY-LONG.
01 CALL-RESULT             USAGE POINTER.
01 CALL-RESULT-PARTS REDEFINES CALL-RESULT.
   05 RESULT               BINARY-LONG.
   05 FILLER               BINARY-LONG.
01 DATA-FD                 BINARY-LONG.
01 TEXT-PTR                USAGE POINTER.
01 TEXT-LEN                BINARY-LONG.
01 TEXT-ROOM               BINARY-LONG.
01 ITEM-I                  BINARY-LONG.
01 ITEM-NODE               BINARY-LONG.
01 ROOT-NODE               BINARY-LONG.
01 KEY-LEN                 BINARY-LONG.
COPY "dataset.cpy".
LINKAGE SECTION.
01 TEXT-BYTES              PIC X(1048576).
COPY "nec-json-nodes.cpy".
PROCEDURE DIVISION.
    CALL "nec-route" USING "GET"  "/baseline11?a&b" "baseline"
    CALL "nec-route" USING "POST" "/baseline11?a&b" "baseline"
    CALL "nec-route" USING "GET"  "/delay/{ms}"     "delay"
    CALL "nec-route" USING "POST" "/echo"           "echo"
    CALL "nec-route" USING "GET"  "/json/{count}?m" "dataset-json"
    CALL "nec-route" USING "POST" "/json?k"         "reorder-json"
    CALL "nec-gzip" USING GZIP-LEVEL
    PERFORM LOAD-DATASET
    *> TLS on 8081 when the harness mounts a certificate
    CALL "access" USING BY REFERENCE CERT-PATH BY VALUE 4 RETURNING READABLE
    IF READABLE = 0
        CALL "nec-listen-tls" USING TLS-PORT "/certs/server.crt" "/certs/server.key"
    END-IF
    CALL "nec-run"
    STOP RUN.

LOAD-DATASET.
    *> /data/dataset.json, read and parsed once, before the workers start. Each
    *> item gets a total member, which every request sets before it writes the
    *> document; the response is an object whose items array is a slice of the
    *> dataset's own.
    CALL "open" USING BY REFERENCE DATA-PATH BY VALUE 0 RETURNING CALL-RESULT
    MOVE RESULT TO DATA-FD
    IF DATA-FD < 0
        DISPLAY "arena: no /data/dataset.json; /json/{count} answers 500" UPON SYSERR
        EXIT PARAGRAPH
    END-IF
    MOVE 1048576 TO TEXT-ROOM
    CALL "malloc" USING BY VALUE TEXT-ROOM RETURNING CALL-RESULT
    SET TEXT-PTR TO CALL-RESULT
    SET ADDRESS OF TEXT-BYTES TO TEXT-PTR
    MOVE ZERO TO TEXT-LEN
    PERFORM FOREVER
        COMPUTE TEXT-ROOM = 1048576 - TEXT-LEN
        CALL "read" USING BY VALUE DATA-FD BY REFERENCE TEXT-BYTES(TEXT-LEN + 1:)
            BY VALUE TEXT-ROOM RETURNING CALL-RESULT
        IF RESULT <= 0
            EXIT PERFORM
        END-IF
        ADD RESULT TO TEXT-LEN
    END-PERFORM
    CALL "close" USING BY VALUE DATA-FD RETURNING CALL-RESULT
    CALL "nec-json-parse" USING DATASET-DOC TEXT-BYTES TEXT-LEN
    MOVE NJ-ROOT OF DATASET-DOC TO ROOT-NODE
    SET ADDRESS OF NJ-NODES TO NJ-NODES-PTR OF DATASET-DOC
    IF NJ-ERROR OF DATASET-DOC NOT = 0 OR ROOT-NODE = 0 OR NOT NJ-ARRAY(ROOT-NODE)
        DISPLAY "arena: /data/dataset.json is not a JSON array" UPON SYSERR
        MOVE ZERO TO ROOT-NODE
        EXIT PARAGRAPH
    END-IF
    MOVE NJ-LEN(ROOT-NODE) TO DS-ITEM-COUNT
    IF DS-ITEM-COUNT > 64
        MOVE 64 TO DS-ITEM-COUNT
    END-IF
    PERFORM VARYING ITEM-I FROM 1 BY 1 UNTIL ITEM-I > DS-ITEM-COUNT
        SET ADDRESS OF NJ-NODES TO NJ-NODES-PTR OF DATASET-DOC
        SET ADDRESS OF NJ-SLOTS TO NJ-SLOTS-PTR OF DATASET-DOC
        MOVE NJ-SLOT(NJ-AT(ROOT-NODE) + ITEM-I - 1) TO ITEM-NODE
        MOVE 5 TO KEY-LEN
        CALL "nec-json-find" USING DATASET-DOC ITEM-NODE "price" KEY-LEN DS-PRICE(ITEM-I)
        MOVE 8 TO KEY-LEN
        CALL "nec-json-find" USING DATASET-DOC ITEM-NODE "quantity" KEY-LEN
            DS-QUANTITY(ITEM-I)
        MOVE 5 TO KEY-LEN
        CALL "nec-json-add" USING DATASET-DOC ITEM-NODE "total" KEY-LEN "i" DS-TOTAL(ITEM-I)
    END-PERFORM
    MOVE 5 TO KEY-LEN
    CALL "nec-json-new" USING DATASET-DOC "o" DS-RESPONSE
    CALL "nec-json-add" USING DATASET-DOC DS-RESPONSE "items" KEY-LEN "a" DS-ITEMS
    CALL "nec-json-add" USING DATASET-DOC DS-RESPONSE "count" KEY-LEN "i" DS-COUNT
    SET ADDRESS OF NJ-NODES TO NJ-NODES-PTR OF DATASET-DOC
    MOVE NJ-AT(ROOT-NODE) TO NJ-AT(DS-ITEMS)
    MOVE ZERO TO NJ-LEN(DS-ITEMS).
END PROGRAM arena.

*> GET and POST /baseline11?a=..&b=..: the sum of a, b and a body's number, in
*> 32 bits (BINARY-LONG arithmetic is plain C in GnuCOBOL; 64-bit is not).
IDENTIFICATION DIVISION.
PROGRAM-ID. baseline.
DATA DIVISION.
WORKING-STORAGE SECTION.
01 TOTAL                   BINARY-LONG.
01 BODY-NUM                BINARY-LONG.
01 BODY-OK                 PIC X.
LINKAGE SECTION.
COPY "necronomicon.cpy".
COPY "nec-views.cpy".
PROCEDURE DIVISION USING NEC-CTX.
    MOVE NEC-ARG-INT(1) TO TOTAL
    ADD NEC-ARG-INT(2) TO TOTAL
    IF NEC-BODY-LEN > 0
        SET ADDRESS OF NEC-BODY-BYTES TO NEC-BODY-PTR
        CALL "nec-to-int" USING NEC-BODY-BYTES NEC-BODY-LEN BODY-NUM BODY-OK
        IF BODY-OK = "Y"
            ADD BODY-NUM TO TOTAL
        END-IF
    END-IF
    SET NEC-TYPE-TEXT TO TRUE
    CALL "nec-write-int" USING NEC-CTX TOTAL
    GOBACK.
END PROGRAM baseline.

*> GET /delay/{ms}: ms, after ms milliseconds. The handler is called again when
*> the time is up, with the number it kept in NEC-STATE.
IDENTIFICATION DIVISION.
PROGRAM-ID. delay.
DATA DIVISION.
WORKING-STORAGE SECTION.
01 STATUS-400              BINARY-SHORT UNSIGNED VALUE 400.
LINKAGE SECTION.
COPY "necronomicon.cpy".
PROCEDURE DIVISION USING NEC-CTX.
    IF NEC-RESUMED
        SET NEC-TYPE-TEXT TO TRUE
        CALL "nec-write-num" USING NEC-CTX NEC-STATE
        GOBACK
    END-IF
    IF NOT NEC-ARG-IS-NUM(1) OR NEC-ARG-NUM(1) < 0
        MOVE STATUS-400 TO NEC-STATUS
        GOBACK
    END-IF
    MOVE NEC-ARG-NUM(1) TO NEC-STATE
    CALL "nec-sleep" USING NEC-CTX NEC-ARG-NUM(1)
    GOBACK.
END PROGRAM delay.

*> POST /echo: the body, as it came.
IDENTIFICATION DIVISION.
PROGRAM-ID. echo.
DATA DIVISION.
LINKAGE SECTION.
COPY "necronomicon.cpy".
COPY "nec-views.cpy".
PROCEDURE DIVISION USING NEC-CTX.
    SET ADDRESS OF NEC-BODY-BYTES TO NEC-BODY-PTR
    SET NEC-TYPE-OCTETS TO TRUE
    CALL "nec-write" USING NEC-CTX NEC-BODY-BYTES NEC-BODY-LEN
    GOBACK.
END PROGRAM echo.

*> GET /json/{count}?m=..: the dataset's first count items, each with its total -
*> price times quantity times m - written by the framework's JSON writer from the
*> parsed dataset; gzipped by the framework when the client asks.
IDENTIFICATION DIVISION.
PROGRAM-ID. dataset-json.
DATA DIVISION.
WORKING-STORAGE SECTION.
01 WANT                    BINARY-LONG.
01 M                       BINARY-LONG.
01 I                       BINARY-LONG.
01 TOTAL                   BINARY-LONG.
01 STATUS-500              BINARY-SHORT UNSIGNED VALUE 500.
COPY "dataset.cpy".
LINKAGE SECTION.
COPY "necronomicon.cpy".
COPY "nec-json-nodes.cpy".
PROCEDURE DIVISION USING NEC-CTX.
    IF DS-RESPONSE = 0
        MOVE STATUS-500 TO NEC-STATUS
        GOBACK
    END-IF
    MOVE ZERO TO WANT
    IF NEC-ARG-IS-INT(1) AND NEC-ARG-INT(1) > 0
        MOVE NEC-ARG-INT(1) TO WANT
    END-IF
    IF WANT > DS-ITEM-COUNT
        MOVE DS-ITEM-COUNT TO WANT
    END-IF
    MOVE ZERO TO M
    ADD 1 TO M
    IF NEC-ARG-IS-INT(2)
        MOVE NEC-ARG-INT(2) TO M
    END-IF
    SET ADDRESS OF NJ-NODES TO NJ-NODES-PTR OF DATASET-DOC
    PERFORM VARYING I FROM 1 BY 1 UNTIL I > WANT
        COMPUTE TOTAL = NJ-INT-VALUE(DS-PRICE(I)) * NJ-INT-VALUE(DS-QUANTITY(I)) * M
        MOVE ZERO TO NJ-INT-VALUE(DS-TOTAL(I))
        ADD TOTAL TO NJ-INT-VALUE(DS-TOTAL(I))
    END-PERFORM
    MOVE WANT TO NJ-LEN(DS-ITEMS)
    MOVE ZERO TO NJ-INT-VALUE(DS-COUNT)
    ADD WANT TO NJ-INT-VALUE(DS-COUNT)
    SET NEC-TYPE-JSON TO TRUE
    CALL "nec-json-write" USING DATASET-DOC DS-RESPONSE NEC-OUT
    GOBACK.
END PROGRAM dataset-json.

*> POST /json?k=..: the body parsed into a document, every array in it reversed and
*> turned right by k places, written back. Reversing an array and then turning it
*> right by r = k mod n is reversing its first r elements, and the rest, in place.
IDENTIFICATION DIVISION.
PROGRAM-ID. reorder-json.
DATA DIVISION.
WORKING-STORAGE SECTION.
01 BODY-DOC.
   COPY "nec-json.cpy".
01 K                       BINARY-LONG.
01 NODE-I                  BINARY-LONG.
01 LOW                     BINARY-LONG.
01 HIGH                    BINARY-LONG.
01 SWAP                    BINARY-LONG.
01 STATUS-400              BINARY-SHORT UNSIGNED VALUE 400.
01 CALL-RESULT             USAGE POINTER.     *> div(): the quotient, then the remainder
01 CALL-RESULT-PARTS REDEFINES CALL-RESULT.
   05 QUOTIENT             BINARY-LONG.
   05 R                    BINARY-LONG.
LINKAGE SECTION.
COPY "necronomicon.cpy".
COPY "nec-views.cpy".
COPY "nec-json-nodes.cpy".
PROCEDURE DIVISION USING NEC-CTX.
    SET ADDRESS OF NEC-BODY-BYTES TO NEC-BODY-PTR
    CALL "nec-json-parse" USING BODY-DOC NEC-BODY-BYTES NEC-BODY-LEN
    IF NJ-ERROR OF BODY-DOC NOT = 0
        MOVE STATUS-400 TO NEC-STATUS
        GOBACK
    END-IF
    MOVE ZERO TO K
    IF NEC-ARG-IS-INT(1)
        MOVE NEC-ARG-INT(1) TO K
    END-IF
    IF K < 0 OR (NOT NEC-ARG-ABSENT(1) AND NOT NEC-ARG-IS-INT(1))
        MOVE STATUS-400 TO NEC-STATUS           *> k is a whole number, 0 or more
        GOBACK
    END-IF
    SET ADDRESS OF NJ-NODES TO NJ-NODES-PTR OF BODY-DOC
    SET ADDRESS OF NJ-SLOTS TO NJ-SLOTS-PTR OF BODY-DOC
    PERFORM VARYING NODE-I FROM 1 BY 1 UNTIL NODE-I > NJ-NODE-COUNT OF BODY-DOC
        IF NJ-ARRAY(NODE-I) AND NJ-LEN(NODE-I) > 1
            CALL "div" USING BY VALUE K BY VALUE NJ-LEN(NODE-I) RETURNING CALL-RESULT
            MOVE NJ-AT(NODE-I) TO LOW
            MOVE LOW TO HIGH
            ADD R TO HIGH
            SUBTRACT 1 FROM HIGH
            PERFORM REVERSE-SLOTS
            MOVE NJ-AT(NODE-I) TO LOW
            ADD R TO LOW
            MOVE NJ-AT(NODE-I) TO HIGH
            ADD NJ-LEN(NODE-I) TO HIGH
            SUBTRACT 1 FROM HIGH
            PERFORM REVERSE-SLOTS
        END-IF
    END-PERFORM
    SET NEC-TYPE-JSON TO TRUE
    CALL "nec-json-write" USING BODY-DOC NJ-ROOT OF BODY-DOC NEC-OUT
    GOBACK.

REVERSE-SLOTS.
    PERFORM UNTIL LOW >= HIGH
        MOVE NJ-SLOT(LOW) TO SWAP
        MOVE NJ-SLOT(HIGH) TO NJ-SLOT(LOW)
        MOVE SWAP TO NJ-SLOT(HIGH)
        ADD 1 TO LOW
        SUBTRACT 1 FROM HIGH
    END-PERFORM.
END PROGRAM reorder-json.
