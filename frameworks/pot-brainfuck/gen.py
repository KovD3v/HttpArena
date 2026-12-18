#!/usr/bin/env python3
"""gen.py: writes pot.bf, an HTCPCP coffee pot (RFC 2324) in Brainfuck.

    python3 gen.py > pot.bf

pot.bf is a filter from stdin to stdout. It reads requests one after another, as they come
on one keep-alive connection, and writes the answer to each before it reads the next. It
knows nothing of sockets: a generic byte pipe (socat, in the Dockerfile) runs one copy per
connection, with the connection as its stdin and stdout.

What pot.bf asks of the Brainfuck it runs on: 8-bit cells that wrap, a tape that goes on to
the right (the list of additions grows into it), "," at the end of input stores 0, and
output that has been written by the time a "," waits for input. bf2c.c, beside this file,
compiles it so.

This file is not part of the image. It is a small macro assembler: it hands out named
cells, tracks where the pointer is, and writes the Brainfuck for setting and moving cells,
if/else, while loops, comparing a cell with constants, printing a string, matching a token
against a list of words (an unrolled trie), and a list of records kept on the tape past
the named cells, walked record by record.
"""

import sys

# ── The rules (scripts/hackathon/htcpcp.py has the same ones) ────────────────

MENU = ["Cream", "Half-and-half", "Whole-milk", "Part-Skim", "Skim", "Non-Dairy",
        "Vanilla", "Almond", "Raspberry", "Chocolate",
        "Whisky", "Rum", "Kahlua", "Aquavit"]
ALCOHOL = {"Whisky", "Rum", "Kahlua", "Aquavit"}
SCHEMES = ["koffie", "q%C3%A6hv%C3%A6", "%D9%82%D9%87%D9%88%D8%A9", "akeita", "koffee",
           "kahva", "kafe", "caf%C3%E8", "%E5%92%96%E5%95%A1", "kava", "k%C3%A1va", "kaffe",
           "coffee", "kafo", "kohv", "kahvi", "%4Baffee", "%CE%BA%CE%B1%CF%86%CE%AD",
           "%E0%A4%95%E0%A5%8C%E0%A4%AB%E0%A5%80", "%E3%82%B3%E3%83%BC%E3%83%92%E3%83%BC",
           "%EC%BB%A4%ED%94%BC", "%D0%BA%D0%BE%D1%84%D0%B5", "%E0%B8%81%E0%B8%B2%E0%B9%81%E0%B8%9F"]
# The headers the pot reads; any other is skipped. Matched without regard to case.
HEADERS = ["content-length", "accept-additions", "transfer-encoding"]

NUL, HT, LF, CR, SP = 0, 9, 10, 13, 32
OWS = [SP, HT]

TEXT = "Content-Type: text/plain\r\n"
ANSWER_400 = ("HTTP/1.1 400 Bad Request\r\n" + TEXT + "Content-Length: 11\r\n"
              "Connection: close\r\n\r\nBad Request")
ANSWER_418 = "HTTP/1.1 418 I'm a teapot\r\n" + TEXT + "Content-Length: 15\r\n\r\nshort and stout"
MENU_TEXT = ", ".join(MENU)
ANSWER_406 = ("HTTP/1.1 406 Not Acceptable\r\n" + TEXT + "Content-Length: %d\r\n\r\n%s"
              % (len(MENU_TEXT), MENU_TEXT))


# ── The assembler ────────────────────────────────────────────────────────────

class Asm:
    """Brainfuck with named cells. Every cell comes with the two cells after it as scratch,
    zero between uses: the if/else idioms below need them, and they cost no copy of the
    cell they test. Bodies are Python callables that write their code when called."""

    def __init__(self):
        self.code = []
        self.pos = 0          # where the pointer is, as far as the code written so far goes
        self.top = 0          # the next free cell
        self.frame = None     # (base, size) while writing code that runs inside a list record

    def cell(self):
        x = self.top
        self.top += 3
        return x

    def emit(self, s):
        self.code.append(s)

    def note(self, text):
        """A comment in the program: anything that is not one of the eight commands."""
        self.emit("\n" + "".join(ch for ch in text if ch not in "+-<>[].,") + "\n")

    def go(self, x):
        if self.frame is not None:
            base, size = self.frame
            assert base - size <= x < base + 2 * size, "record code reached outside its record"
        d = x - self.pos
        self.emit(">" * d if d > 0 else "<" * -d)
        self.pos = x

    def add(self, x, k):
        k %= 256
        if k:
            self.go(x)
            self.emit("+" * k if k <= 128 else "-" * (256 - k))

    def clear(self, x):
        self.go(x)
        self.emit("[-]")

    def set(self, x, k):
        self.clear(x)
        self.add(x, k)

    def move(self, src, *dsts):
        """Every dst += src (times its factor, for a (cell, factor) pair); src = 0."""
        self.go(src)
        self.emit("[-")
        for d in dsts:
            cell, f = d if isinstance(d, tuple) else (d, 1)
            self.add(cell, f)
        self.go(src)
        self.emit("]")

    def copy(self, src, dst, tmp):
        """dst += src, through tmp (zero before and after)."""
        self.move(src, dst, tmp)
        self.move(tmp, src)

    def read(self, x):
        self.go(x)
        self.emit(",")

    def write(self, x):
        self.go(x)
        self.emit(".")

    def puts(self, s, tmp):
        """Print a constant string through tmp (zero before and after)."""
        prev = 0
        for ch in s.encode("latin-1"):
            self.add(tmp, ch - prev)
            self.write(tmp)
            prev = ch
        self.add(tmp, -prev)

    # Control flow. x+1 (a) and x+2 (b) are x's scratch cells, zero on the way in and out.

    def if_nz(self, x, body):
        """if x != 0: body. x may change in the body; a nested if on x is fine."""
        a = x + 1
        self.add(a, 1)
        self.go(x)
        self.emit("[")
        self.add(a, -1)
        self.go(x)
        body()
        self.go(a)
        self.emit("]>[->]")   # taken: at a, step to b (0); not taken: at x, a = 1: clear it, step to b
        self.pos = x + 2

    def if_z(self, x, body):
        """if x == 0: body."""
        a = x + 1
        self.add(a, 1)
        self.go(x)
        self.emit("[>-]>[-")  # x != 0: a = 0, pointer to b (0), skip; x == 0: pointer to a (1), enter
        self.pos = a
        body()
        self.go(a)
        self.emit(">]")
        self.pos = x + 2

    def if_else(self, x, then, other):
        a = x + 1
        self.add(a, 1)
        self.go(x)
        self.emit("[")
        self.add(a, -1)
        self.go(x)
        then()
        self.go(a)
        self.emit("]>[-")
        self.pos = a
        other()
        self.go(a)
        self.emit(">]")
        self.pos = x + 2

    def while_nz(self, x, body):
        self.go(x)
        self.emit("[")
        body()
        self.go(x)
        self.emit("]")

    def shift(self, n):
        """Move the pointer n records along the list, keeping its place within the record:
        the code that follows addresses the same fields of another record."""
        base, size = self.frame
        k = n * size
        self.emit(">" * k if k > 0 else "<" * -k)

    # Comparisons with constants: flag = 1 or 0, the cell compared is left as it was.

    def in_set(self, c, chars, flag):
        """flag = 1 if c is one of chars."""
        self.clear(flag)
        prev = 0
        for k in sorted(set(chars)):
            self.add(c, -(k - prev))
            self.if_z(c, lambda: self.set(flag, 1))
            prev = k
        self.add(c, prev)

    def not_in_set(self, c, chars, flag):
        """flag = 1 if c is none of chars."""
        self.set(flag, 1)
        prev = 0
        for k in sorted(set(chars)):
            self.add(c, -(k - prev))
            self.if_z(c, lambda: self.clear(flag))
            prev = k
        self.add(c, prev)


class Trie:
    def __init__(self):
        self.kids = {}
        self.word = None


def trie_of(words):
    root = Trie()
    for i, w in enumerate(words):
        t = root
        for ch in w:
            t = t.kids.setdefault(ch, Trie())
        t.word = i
    return root


# ── The pot ──────────────────────────────────────────────────────────────────

def pot():
    g = Asm()
    C = lambda s: [ord(ch) for ch in s]
    cells = lambda n: [g.cell() for _ in range(n)]

    # The named cells. Flags are 0 or 1; every one has a single job. The cells tested
    # against the current char sit next to it, and each depth of the trie keeps its cells
    # together: the program is shorter when the pointer has less far to go.
    c, f, t0 = cells(3)
    pdg, cdg, qdg, hend, aend, acomma, semi, nm, pend, peq, qgo, isq, ok, cend, sm = cells(15)
    depth = 1 + max(len(w) for w in SCHEMES + MENU + HEADERS)
    lv_ch, lv_m, lv_h, lv_t, lv_fin = [c], [], [], [], []
    for _ in range(depth + 1):
        lv_fin.append(g.cell())
        lv_m.append(g.cell())
        lv_h.append(g.cell())
        lv_t.append(g.cell())
        lv_ch.append(g.cell())
    alive, eof = cells(2)
    # per request
    bad400, bad406, teapot, alcohol, have, stop, cl, nd, nz = cells(9)
    L = cells(4)                       # the body's length in decimal, ones first
    inh, kcl, kaa, kte, aago = cells(5)
    d1f, d2f, d3f, more, aitem = cells(5)
    # per addition
    idx, nlen, ialc, qhi, qlo, qp = cells(6)
    qi, qd1, qd2, qd3, dot, p1, p2, p3 = cells(8)
    ctmp, b1, bst, todo, pf = cells(5)
    carry = cells(len(L) - 1)

    # The list of additions: one record per addition with a q above 0, kept sorted as they
    # come in, highest q first and equal q in the order they were asked for. The records
    # start at B, past a sentinel record of zeros; M is 1 in every record in use. CIDX, CHI,
    # CLO and INS are the cart that carries an addition along the list.
    (M, IDX, HI, LO, CIDX, CHI, CLO, INS, FST,
     T1, T2, T3, G_, L_, E_, GT, PT) = range(0, 51, 3)
    SIZE = 51
    B = g.top + SIZE
    R = lambda off: B + off

    def read():
        g.read(c)

    def skip_ows():
        g.in_set(c, OWS, f)
        g.while_nz(f, lambda: (read(), g.in_set(c, OWS, f)))

    def skip_to(chars):
        """Read until c is one of chars, or 0: the end of the input."""
        g.not_in_set(c, [NUL] + chars, f)
        g.while_nz(f, lambda: (read(), g.not_in_set(c, [NUL] + chars, f)))

    def is_digit(flag):
        g.in_set(c, range(48, 58), flag)

    def if_char(ch, body):
        """if c == ch: body (c is ch again inside)."""
        g.add(c, -ord(ch))
        g.if_z(c, lambda: (g.add(c, ord(ch)), body(), g.add(c, -ord(ch))))
        g.add(c, ord(ch))

    def unless_char(ch, body):
        """if c != ch: body (c as it was inside)."""
        g.add(c, -ord(ch))
        g.if_nz(c, lambda: (g.add(c, ord(ch)), body(), g.add(c, -ord(ch))))
        g.add(c, ord(ch))

    def expect(ch):
        """If ok: read a char; it has to be ch, or ok = 0."""
        g.if_nz(ok, lambda: (read(), unless_char(ch, lambda: g.clear(ok))))

    def digit_into(x):
        """x += c - '0'."""
        g.copy(c, x, t0)
        g.add(x, -48)

    def times10(x):
        g.move(x, (t0, 10))
        g.move(t0, x)

    # ── matching a token against a list of words ──

    def trie(words, fold, terms, on_word):
        """The token's first char is in c. Reads on while the chars read continue one of
        the words, then leaves in c the first char that does not. on_word(i) writes the
        code run when the chars read are word i exactly and the char after it is one of
        terms. Unrolled: a node's code reads the next char and holds its children's code;
        the node where the token ends leaves its char in its fin, passed up level by level."""
        def node(t, lv):
            cur, m, h, fin = lv_ch[lv], lv_m[lv], lv_h[lv], lv_fin[lv]
            for ch, sub in sorted(t.kids.items()):
                variants = {ch, ch.lower(), ch.upper()} if fold else {ch}

                def child(sub=sub):
                    g.clear(h)
                    g.set(m, 1)
                    g.read(lv_ch[lv + 1])
                    node(sub, lv + 1)
                    g.move(lv_fin[lv + 1], fin)
                g.in_set(cur, C("".join(variants)), h)
                g.if_nz(h, child)

            def ends_here():
                if t.word is not None:
                    tf = lv_t[lv]
                    g.in_set(cur, terms, tf)
                    g.if_nz(tf, lambda: (g.clear(tf), on_word(t.word)))
                if lv:
                    g.move(cur, fin)
                else:
                    g.copy(c, fin, t0)
            g.if_z(m, ends_here)
            g.clear(m)
        node(trie_of(words), 0)
        g.clear(c)
        g.move(lv_fin[0], c)

    # ── the request line: <method> <target> HTTP/1.1 ──

    def path():
        """c is the '/' before the pot: /pot-<digits>, then a space."""
        for ch in "pot-":
            expect(ch)

        def digits():
            read()
            is_digit(pdg)

            def one():
                g.set(nd, 1)
                unless_char("0", lambda: g.set(nz, 1))
                read()
                is_digit(pdg)
            g.while_nz(pdg, one)
            g.if_z(nd, lambda: g.clear(ok))
            unless_char(" ", lambda: g.clear(ok))
        g.if_nz(ok, digits)

    def absolute():
        """c is the first char of <coffee-scheme>://<host>/pot-<digits>."""
        g.clear(sm)
        trie(SCHEMES, False, C(":"), lambda i: g.set(sm, 1))
        g.if_z(sm, lambda: g.clear(ok))
        g.clear(sm)
        expect("/")
        expect("/")

        def host():
            read()
            skip_to(C("/") + [SP, LF])
            unless_char("/", lambda: g.clear(ok))
        g.if_nz(ok, host)
        g.if_nz(ok, path)

    def target():
        g.set(ok, 1)
        read()
        g.add(c, -ord("/"))
        g.if_else(c, lambda: (g.add(c, ord("/")), absolute(), g.add(c, -ord("/"))),
                     lambda: (g.add(c, ord("/")), path(), g.add(c, -ord("/"))))
        g.add(c, ord("/"))
        g.if_else(ok, lambda: g.if_z(nz, lambda: g.set(teapot, 1)),
                      lambda: (g.set(bad400, 1), skip_to([SP, LF])))

    def request_line():
        """c is the method's first char. Every method is answered alike: BREW and POST are."""
        g.note("request line")
        skip_to([SP, LF])
        g.add(c, -SP)
        g.if_else(c, lambda: g.set(bad400, 1),
                     lambda: (g.add(c, SP), target(), g.add(c, -SP)))
        g.add(c, SP)
        skip_to([LF])

    # ── Content-Length ──

    def content_length():
        """c is the ':'. Up to two digits: a pot's body is a word."""
        g.note("content length")
        read()
        skip_ows()
        g.clear(cl)
        is_digit(cdg)

        def one():
            g.if_nz(d2f, lambda: g.set(d3f, 1))
            g.if_nz(d1f, lambda: g.set(d2f, 1))
            g.set(d1f, 1)
            times10(cl)
            digit_into(cl)
            read()
            is_digit(cdg)
        g.while_nz(cdg, one)
        skip_ows()
        g.in_set(c, [NUL, CR, LF], cend)
        g.if_z(cend, lambda: g.set(bad400, 1))
        g.clear(cend)
        g.if_z(d1f, lambda: g.set(bad400, 1))
        g.if_nz(d3f, lambda: g.set(bad400, 1))
        for x in (d1f, d2f, d3f):
            g.clear(x)

    # ── the list ──

    def inc_length():
        """L += 1, in decimal."""
        def bump(i):
            g.add(L[i], 1)
            if i + 1 < len(L):
                g.copy(L[i], carry[i], ctmp)
                g.add(carry[i], -10)
                g.if_z(carry[i], lambda: (g.clear(L[i]), bump(i + 1)))
                g.clear(carry[i])
        bump(0)

    def q_greater(ahi, alo, bhi, blo, gt):
        """gt = 1 if the q (ahi, alo) is above the q (bhi, blo). In a record."""
        def cmp(x, y):
            # G_ = x > y, L_ = x < y: count both down together
            g.copy(x, R(T1), R(T3))
            g.copy(y, R(T2), R(T3))

            def step():
                g.if_else(R(T1), lambda: (g.add(R(T1), -1), g.add(R(T2), -1)),
                                 lambda: (g.clear(R(T2)), g.set(R(L_), 1)))
            g.while_nz(R(T2), step)
            g.if_nz(R(T1), lambda: (g.clear(R(T1)), g.set(R(G_), 1)))
        g.set(R(E_), 1)
        cmp(ahi, bhi)
        g.if_nz(R(G_), lambda: (g.clear(R(G_)), g.clear(R(E_)), g.set(gt, 1)))
        g.if_nz(R(L_), lambda: (g.clear(R(L_)), g.clear(R(E_))))

        def lows():
            g.clear(R(E_))
            cmp(alo, blo)
            g.if_nz(R(G_), lambda: (g.clear(R(G_)), g.set(gt, 1)))
            g.clear(R(L_))
        g.if_nz(R(E_), lows)

    def insert():
        """Put the addition (idx, qhi, qlo) in the list, after every record with a q as high
        or higher. The cart carries it along; once it is past its place it trades places
        with each record it meets, which moves the rest of the list one record down."""
        g.note("insert into the list")
        g.move(idx, R(CIDX))
        g.move(qhi, R(CHI))
        g.move(qlo, R(CLO))
        g.frame = (B, SIZE)

        def step():
            g.if_z(R(INS), lambda: (q_greater(R(CHI), R(CLO), R(HI), R(LO), R(GT)),
                                    g.move(R(GT), R(INS))))

            def swap():
                for a_, b_ in ((CIDX, IDX), (CHI, HI), (CLO, LO)):
                    g.move(R(b_), R(T1))
                    g.move(R(a_), R(b_))
                    g.move(R(T1), R(a_))
            g.if_nz(R(INS), swap)
            for fld in (CIDX, CHI, CLO, INS):
                g.move(R(fld), R(SIZE + fld))
            g.shift(1)
        g.while_nz(R(M), step)
        for a_, b_ in ((CIDX, IDX), (CHI, HI), (CLO, LO)):
            g.move(R(a_), R(b_))
        g.clear(R(INS))
        g.set(R(M), 1)
        g.while_nz(R(M), lambda: g.shift(-1))
        g.frame = None
        g.pos -= SIZE           # on the sentinel's M: a record before the first

    def print_name(x):
        """Print MENU[x - 1]. In a record."""
        g.copy(x, R(T1), R(T2))
        for name in MENU:
            g.add(R(T1), -1)
            g.if_z(R(T1), lambda name=name: g.puts(name, R(PT)))
        g.clear(R(T1))

    def walk_back():
        """From the record after the last, back to the sentinel, emptying M on the way."""
        g.shift(-1)
        g.while_nz(R(M), lambda: (g.clear(R(M)), g.shift(-1)))
        g.frame = None
        g.pos -= SIZE

    def print_list():
        """The body: every record's name, joined by ', '. Empties the list."""
        g.note("print the list")
        g.set(R(FST), 1)
        g.frame = (B, SIZE)

        def step():
            g.if_else(R(FST), lambda: g.clear(R(FST)), lambda: g.puts(", ", R(PT)))
            print_name(R(IDX))
            for fld in (IDX, HI, LO):
                g.clear(R(fld))
            g.shift(1)
        g.while_nz(R(M), step)
        g.clear(R(FST))
        walk_back()

    def clear_list():
        g.note("empty the list")
        g.go(R(M))
        g.frame = (B, SIZE)
        g.while_nz(R(M), lambda: ([g.clear(R(fld)) for fld in (IDX, HI, LO)], g.shift(1)))
        walk_back()

    # ── Accept-Additions ──

    def finish_item():
        """An addition is read. A name off the menu makes the answer a 406; one with a q
        above 0 goes in the list, and counts toward Safe and the body's length."""
        def on_menu():
            g.if_nz(qhi, lambda: g.set(qp, 1))
            g.if_nz(qlo, lambda: g.set(qp, 1))

            def wanted():
                g.clear(qp)
                g.if_nz(ialc, lambda: g.set(alcohol, 1))
                g.if_nz(have, lambda: (inc_length(), inc_length()))
                g.set(have, 1)
                g.while_nz(nlen, lambda: (inc_length(), g.add(nlen, -1)))
                insert()
            g.if_nz(qp, wanted)
        g.if_else(idx, on_menu, lambda: g.set(bad406, 1))
        for x in (idx, nlen, ialc, qhi, qlo):
            g.clear(x)

    def q_value():
        """c is the '=' of q=: [digits][.digits], three decimals kept. qhi = the integer part
        times 10 plus the first decimal, qlo = the next two: (qhi, qlo) orders as q does."""
        for x in (qi, qd1, qd2, qd3, dot, p1, p2, p3):
            g.clear(x)
        read()
        ends = [NUL, CR, LF] + C(";,")
        g.not_in_set(c, ends, qgo)

        def one():
            is_digit(qdg)

            def decimal():
                g.if_nz(p3, lambda: (g.clear(p3), digit_into(qd3)))
                g.if_nz(p2, lambda: (g.clear(p2), digit_into(qd2), g.set(p3, 1)))
                g.if_nz(p1, lambda: (g.clear(p1), digit_into(qd1), g.set(p2, 1)))

            def integer():
                times10(qi)
                digit_into(qi)
            g.if_nz(qdg, lambda: (g.clear(qdg), g.if_else(dot, decimal, integer)))
            if_char(".", lambda: g.if_z(dot, lambda: (g.set(dot, 1), g.set(p1, 1))))
            read()
            g.not_in_set(c, ends, qgo)
        g.while_nz(qgo, one)
        g.clear(qhi)
        g.move(qi, (qhi, 10))
        g.move(qd1, qhi)
        g.clear(qlo)
        g.move(qd2, (qlo, 10))
        g.move(qd3, qlo)
        for x in (dot, p1, p2, p3):
            g.clear(x)

    def param():
        """c is a ';': a parameter, <name>[=<value>]. Only q counts."""
        read()
        skip_ows()
        g.in_set(c, C("qQ"), isq)
        g.if_nz(isq, lambda: (read(), skip_ows()))
        g.in_set(c, [NUL, CR, LF] + C("=;,"), pend)
        g.if_z(pend, lambda: (g.clear(isq), skip_to([CR, LF] + C("=;,"))))
        g.clear(pend)
        g.in_set(c, C("="), peq)
        g.if_nz(peq, lambda: (g.clear(peq),
                              g.if_else(isq, q_value,
                                        lambda: (read(), skip_to([CR, LF] + C(";,"))))))
        g.clear(isq)

    def addition():
        """c is the first char of an addition: <name>[;<param>]..."""
        def on_word(i):
            g.set(idx, i + 1)
            g.set(nlen, len(MENU[i]))
            if MENU[i] in ALCOHOL:
                g.set(ialc, 1)
        trie(MENU, False, [NUL, HT, LF, CR, SP] + C(",;"), on_word)

        def named():
            # a name, spaces, then anything but , or ; is a name with a space in it
            skip_ows()
            g.in_set(c, [NUL, CR, LF] + C(",;"), nm)
            g.if_z(nm, lambda: (g.clear(idx), g.clear(nlen), g.clear(ialc)))
            g.clear(nm)
        g.if_nz(idx, named)
        g.if_z(idx, lambda: skip_to([CR, LF] + C(",;")))
        g.set(qhi, 10)
        g.clear(qlo)
        g.in_set(c, C(";"), semi)
        g.while_nz(semi, lambda: (g.clear(semi), param(), g.in_set(c, C(";"), semi)))
        finish_item()

    def accept_additions():
        """c is the ':'. Additions separated by commas; empty ones are skipped."""
        g.note("accept additions")
        read()
        g.set(more, 1)

        def one():
            skip_ows()
            g.in_set(c, [NUL, CR, LF], aend)
            g.in_set(c, C(","), acomma)
            g.set(aitem, 1)
            g.if_nz(aend, lambda: g.clear(aitem))
            g.if_nz(acomma, lambda: (g.clear(aitem), g.clear(acomma), read()))

            def item():
                g.clear(aitem)
                addition()
                g.in_set(c, C(","), acomma)
                g.if_nz(acomma, lambda: (g.clear(acomma), read()))
                g.if_nz(bad406, lambda: g.clear(more))   # a 406 already: nothing after counts
            g.if_nz(aitem, item)
            g.if_nz(aend, lambda: (g.clear(aend), g.clear(more)))
        g.while_nz(more, one)

    # ── headers ──

    def header_line():
        """c is the first char of a header line, not the empty line."""
        trie(HEADERS, True, C(":"), lambda i: g.set((kcl, kaa, kte)[i], 1))
        g.if_nz(kcl, lambda: (g.clear(kcl), content_length()))

        def additions():
            g.clear(kaa)
            g.set(aago, 1)
            g.if_nz(teapot, lambda: g.clear(aago))   # 418 whatever else is asked
            g.if_nz(bad406, lambda: g.clear(aago))
            g.if_nz(aago, lambda: (g.clear(aago), accept_additions()))
        g.if_nz(kaa, additions)
        g.if_nz(kte, lambda: (g.clear(kte), g.set(bad400, 1)))   # no chunked bodies
        skip_to([LF])

    def headers():
        g.note("headers")
        g.set(inh, 1)

        def line():
            read()
            g.in_set(c, [NUL, CR, LF], hend)

            def end():
                g.clear(hend)
                g.clear(inh)
                g.if_z(c, lambda: g.set(eof, 1))
                if_char("\r", lambda: (read(), g.if_z(c, lambda: g.set(eof, 1)),
                                       g.set(c, CR)))
            g.if_else(hend, end, header_line)
        g.while_nz(inh, line)

    def body():
        """Content-Length bytes. The pot stops when they are exactly 'stop'. A 0 is the end
        of the input here too: a command has none, and a request cut short gets no answer."""
        g.note("body")
        g.copy(cl, b1, t0)
        g.add(b1, -4)
        g.set(bst, 1)
        g.if_nz(b1, lambda: (g.clear(b1), g.clear(bst)))   # bst: it could still be 'stop'

        def byte():
            read()
            g.add(cl, -1)
            g.if_z(c, lambda: (g.set(eof, 1), g.clear(cl)))
        for ch in "stop":
            g.if_nz(cl, lambda ch=ch: (byte(), unless_char(ch, lambda: g.clear(bst))))
        g.while_nz(cl, byte)
        g.move(bst, stop)

    # ── the answer ──

    def print_length():
        g.clear(pf)
        for i in (3, 2, 1, 0):
            if i:
                g.if_nz(L[i], lambda: g.set(pf, 1))
            else:
                g.set(pf, 1)
            g.if_nz(pf, lambda i=i: (g.add(L[i], 48), g.write(L[i]), g.add(L[i], -48)))
        g.clear(pf)

    def respond():
        g.note("answer")
        g.set(todo, 1)
        g.if_nz(bad400, lambda: (g.clear(todo), g.puts(ANSWER_400, t0)))
        g.if_nz(teapot, lambda: g.if_nz(todo, lambda: (g.clear(todo), g.puts(ANSWER_418, t0))))
        g.if_nz(bad406, lambda: g.if_nz(todo, lambda: (g.clear(todo), g.puts(ANSWER_406, t0))))

        def coffee():
            g.clear(todo)
            g.puts("HTTP/1.1 200 OK\r\n" + TEXT + "Safe: ", t0)
            g.if_else(alcohol, lambda: g.puts("no", t0), lambda: g.puts("if-user-awake", t0))
            g.puts("\r\nContent-Length: ", t0)

            def listed():
                print_length()
                g.puts("\r\n\r\n", t0)
                print_list()
            g.if_else(stop, lambda: g.puts("7\r\n\r\nstopped", t0),
                            lambda: g.if_else(have, listed,
                                              lambda: g.puts("5\r\n\r\nblack", t0)))
        g.if_nz(todo, coffee)
        clear_list()

    def request():
        for x in [bad400, bad406, teapot, alcohol, have, stop, cl, nd, nz] + L:
            g.clear(x)
        read()
        g.in_set(c, [CR, LF], f)            # empty lines before a request are skipped
        g.while_nz(f, lambda: (read(), g.in_set(c, [CR, LF], f)))
        g.if_z(c, lambda: g.set(eof, 1))

        def rest():
            request_line()
            headers()
            g.if_nz(bad400, lambda: g.clear(cl))  # a 400 closes the connection: no body read
            g.if_z(eof, body)
            g.if_z(eof, respond)
        g.if_z(eof, rest)
        g.if_nz(eof, lambda: g.clear(alive))
        g.if_nz(bad400, lambda: g.clear(alive))   # a 400 closes the connection

    g.note("pot: an HTCPCP coffee pot RFC 2324 in Brainfuck")
    g.note("written by gen py from the rules: edit that and run it again; not this")
    g.note("it needs 8 bit cells that wrap; a tape that goes on to the right; a read at the end")
    g.note("of input stores 0; output written out before a read waits for input")
    g.set(alive, 1)
    g.while_nz(alive, request)
    return "".join(g.code), B, SIZE


def wrap(code, width=100):
    out, line = [], ""
    for part in code.split("\n"):
        if part and not any(ch in "+-<>[].," for ch in part):
            if line:
                out.append(line)
                line = ""
            out.append(part.strip())
            continue
        for ch in part:
            line += ch
            if len(line) == width:
                out.append(line)
                line = ""
    if line:
        out.append(line)
    return "\n".join(out) + "\n"


def main():
    code, base, size = pot()
    depth = 0
    for ch in code:
        depth += {"[": 1, "]": -1}.get(ch, 0)
        assert depth >= 0
    assert depth == 0
    sys.stdout.write(wrap(code))
    ops = sum(ch in "+-<>[].," for ch in code)
    sys.stderr.write("pot.bf: %d commands; the list starts at cell %d, %d cells a record\n"
                     % (ops, base, size))


if __name__ == "__main__":
    main()
