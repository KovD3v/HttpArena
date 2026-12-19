>>SOURCE FORMAT FREE
*> HttpArena's HTTP/1.1 profiles, on Necronomicon: the routes, and a handler for
*> each. The framework does the rest - workers, connections, HTTP/1.1, routing,
*> parameters, TLS, gzip, timers.
IDENTIFICATION DIVISION.
PROGRAM-ID. arena.
DATA DIVISION.
WORKING-STORAGE SECTION.
01 TLS-PORT                BINARY-LONG VALUE 8081.
01 GZIP-LEVEL              BINARY-LONG VALUE 1.
01 CERT-PATH               PIC X(18) VALUE Z"/certs/server.crt".
01 READABLE                BINARY-LONG.
PROCEDURE DIVISION.
    CALL "nec-route" USING "GET"  "/baseline11?a&b" "baseline"
    CALL "nec-route" USING "POST" "/baseline11?a&b" "baseline"
    CALL "nec-route" USING "GET"  "/delay/{ms}"     "delay"
    CALL "nec-route" USING "POST" "/echo"           "echo"
    CALL "nec-gzip" USING GZIP-LEVEL
    *> TLS on 8081 when the harness mounts a certificate
    CALL "access" USING BY REFERENCE CERT-PATH BY VALUE 4 RETURNING READABLE
    IF READABLE = 0
        CALL "nec-listen-tls" USING TLS-PORT "/certs/server.crt" "/certs/server.key"
    END-IF
    CALL "nec-run"
    STOP RUN.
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
