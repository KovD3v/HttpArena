/* bf2c: a small optimizing Brainfuck compiler. It writes C.
 *
 *     bf2c < program.bf > program.c
 *     cc -O2 -static -nostdlib -fno-pie -no-pie -fno-stack-protector -o program program.c
 *
 * The program it writes runs on x86-64 Linux, and needs no C library: it makes three
 * system calls, read, write and exit_group.
 *
 * The Brainfuck it compiles: cells of 8 bits that wrap, a tape of 1 << 24 cells with the
 * pointer starting at its left end, "," stores the next byte of stdin or 0 at its end, "."
 * writes the cell to stdout, and every other character is a comment. Output is buffered,
 * and the buffer is written out whenever the program needs input it has not got yet, and at
 * exit: a program that answers one request before it reads the next is heard, and the
 * answers to requests that came in together go out together.
 *
 * The optimizations are the usual ones: runs of + - > < are folded, pointer moves within a
 * run of code without loops become offsets, and a loop whose body only adds and moves,
 * ends where it started, and takes 1 from its own cell each time round (a clear, a move, a
 * copy, a multiplication) becomes the additions it adds up to.
 */
#include <stdio.h>
#include <stdlib.h>

enum { ADD, MOVE, OUT, IN, OPEN, CLOSE };

typedef struct {
    int op, n;
} Op;

static Op *ops;
static int nops, cap;

static void push(int op, int n)
{
    if (nops && ops[nops - 1].op == op && (op == ADD || op == MOVE)) {
        ops[nops - 1].n += n;
        return;
    }
    if (nops == cap) {
        cap = cap ? 2 * cap : 4096;
        ops = realloc(ops, cap * sizeof *ops);
        if (!ops) {
            perror("bf2c");
            exit(1);
        }
    }
    ops[nops].op = op;
    ops[nops].n = n;
    nops++;
}

static const char *prelude =
    "/* Compiled from Brainfuck by bf2c, for x86-64 Linux. It needs no C library: it makes\n"
    " * three system calls, read, write and exit_group. Build: cc -O2 -static -nostdlib\n"
    " * -fno-pie -no-pie -fno-stack-protector. */\n"
    "\n"
    "static unsigned char tape[1 << 24];\n"
    "static unsigned char ibuf[1 << 16], obuf[1 << 16];\n"
    "static long ipos, ilen, olen;\n"
    "\n"
    "static long sys(long n, long a, long b, long c)\n"
    "{\n"
    "    long r;\n"
    "    __asm__ volatile (\"syscall\" : \"=a\"(r) : \"a\"(n), \"D\"(a), \"S\"(b), \"d\"(c)\n"
    "                      : \"rcx\", \"r11\", \"memory\");\n"
    "    return r;\n"
    "}\n"
    "\n"
    "__attribute__((noreturn)) static void quit(void)\n"
    "{\n"
    "    for (;;)\n"
    "        sys(231, 0, 0, 0);                          /* exit_group */\n"
    "}\n"
    "\n"
    "static void flush_out(void)\n"
    "{\n"
    "    long off = 0, w;\n"
    "    while (off < olen) {\n"
    "        w = sys(1, 1, (long)(obuf + off), olen - off);  /* write */\n"
    "        if (w == -4)                                /* EINTR */\n"
    "            continue;\n"
    "        if (w <= 0)                                 /* the reader is gone */\n"
    "            quit();\n"
    "        off += w;\n"
    "    }\n"
    "    olen = 0;\n"
    "}\n"
    "\n"
    "static inline void out(unsigned char c)\n"
    "{\n"
    "    if (olen == (long)sizeof obuf)\n"
    "        flush_out();\n"
    "    obuf[olen++] = c;\n"
    "}\n"
    "\n"
    "static inline unsigned char in(void)\n"
    "{\n"
    "    long r;\n"
    "    if (ipos == ilen) {\n"
    "        flush_out();\n"
    "        do\n"
    "            r = sys(0, 0, (long)ibuf, sizeof ibuf);   /* read */\n"
    "        while (r == -4);\n"
    "        if (r <= 0)\n"
    "            return 0;\n"
    "        ipos = 0;\n"
    "        ilen = r;\n"
    "    }\n"
    "    return ibuf[ipos++];\n"
    "}\n"
    "\n"
    "/* The kernel starts the program here, with no C library to set anything up. */\n"
    "__asm__(\".globl _start\\n_start:\\n\\txor %ebp, %ebp\\n\\tand $-16, %rsp\\n\\tcall run\\n\");\n"
    "\n"
    "__attribute__((noreturn, used)) void run(void)\n"
    "{\n"
    "    unsigned char *p = tape, v;\n";

/* If the loop opening at ops[i] is a simple one, write what it adds up to and return the
 * index of its CLOSE; else return -1. */
static int simple_loop(int i, int off)
{
    int offs[64], deltas[64], n = 0, pos = 0, j, k, self = 0;

    for (j = i + 1; j < nops && ops[j].op != CLOSE; j++) {
        if (ops[j].op == MOVE) {
            pos += ops[j].n;
        } else if (ops[j].op == ADD) {
            for (k = 0; k < n && offs[k] != pos; k++)
                ;
            if (k == n) {
                if (n == 64)
                    return -1;
                offs[n] = pos;
                deltas[n++] = 0;
            }
            deltas[k] += ops[j].n;
        } else {
            return -1;      /* a nested loop, or I/O */
        }
    }
    if (j == nops || pos != 0)
        return -1;
    for (k = 0; k < n; k++)
        if (offs[k] == 0)
            self = deltas[k] & 255;
    if (self != 255 && self != 1)
        return -1;
    if (n == 1) {
        printf("p[%d] = 0;\n", off);
        return j;
    }
    printf(self == 255 ? "v = p[%d];\n" : "v = -p[%d];\n", off);
    for (k = 0; k < n; k++)
        if (offs[k] != 0 && (deltas[k] & 255))
            printf("p[%d] += v * %d;\n", off + offs[k], deltas[k] & 255);
    printf("p[%d] = 0;\n", off);
    return j;
}

int main(void)
{
    int ch, i, j, depth = 0, off = 0;

    while ((ch = getchar()) != EOF) {
        switch (ch) {
        case '+': push(ADD, 1); break;
        case '-': push(ADD, -1); break;
        case '>': push(MOVE, 1); break;
        case '<': push(MOVE, -1); break;
        case '.': push(OUT, 0); break;
        case ',': push(IN, 0); break;
        case '[': push(OPEN, 0); depth++; break;
        case ']':
            push(CLOSE, 0);
            if (--depth < 0) {
                fprintf(stderr, "bf2c: unmatched ]\n");
                return 1;
            }
            break;
        }
    }
    if (depth) {
        fprintf(stderr, "bf2c: unmatched [\n");
        return 1;
    }

    fputs(prelude, stdout);
    for (i = 0; i < nops; i++) {
        switch (ops[i].op) {
        case ADD:
            if (ops[i].n & 255)
                printf("p[%d] += %d;\n", off, ops[i].n & 255);
            break;
        case MOVE:
            off += ops[i].n;
            break;
        case OUT:
            printf("out(p[%d]);\n", off);
            break;
        case IN:
            printf("p[%d] = in();\n", off);
            break;
        case OPEN:
            j = simple_loop(i, off);
            if (j >= 0) {
                i = j;
                break;
            }
            if (off)
                printf("p += %d;\n", off);
            off = 0;
            printf("while (*p) {\n");
            break;
        case CLOSE:
            if (off)
                printf("p += %d;\n", off);
            off = 0;
            printf("}\n");
            break;
        }
    }
    printf("flush_out();\nquit();\n}\n");
    return 0;
}
