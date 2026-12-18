# pot-brainfuck

An HTCPCP coffee pot ([RFC 2324](https://www.rfc-editor.org/rfc/rfc2324)) for the December Hackathon, written in Brainfuck.

## How it works

- **`pot.bf`** is the pot. It reads requests on stdin and writes the answers on stdout, one request after another, as they come on one keep-alive connection. It parses the request line, matches the target (`/pot-N`, or one of the 23 coffee schemes byte for byte), reads `Content-Length` and `Accept-Additions` (header names in any case), matches each addition against the menu, keeps those with a q above 0 in a list on the tape, sorted by q as they come in, and writes the answer: 418, 406 with the menu, or 200 with `Safe` and the additions, `black` or `stopped`. A request it can't parse gets a 400 and the connection is closed.
- **`bf2c.c`** compiles Brainfuck to C, and gcc compiles that to a static x86-64 binary with no C library: it makes three system calls, read, write and exit_group. Output is buffered, and written out whenever the program needs input it hasn't got yet.
- **socat** is the network, and knows nothing about HTTP. One socat per CPU listens on :8080 (`SO_REUSEPORT`); each accepts a connection, forks, and runs `/pot` with the connection as its stdin and stdout. The pot exits when the client closes the connection.
- **`gen.py`** wrote `pot.bf`. It's a small macro assembler: named cells, pointer tracking, if/else, while loops, constant compares, string output, an unrolled trie matcher, and a list of records walked along the tape. The image doesn't run it; after a change to it, run `python3 gen.py > pot.bf`.

## What `pot.bf` needs from a Brainfuck

8-bit cells that wrap, a tape that goes on to the right, `,` at the end of input stores 0, and output written out before a `,` waits for input. An interpreter that writes on every `.` will do, only slower.

## Limits

`Content-Length` up to 99 (a pot's command is a word), no chunked bodies, and q to three decimals, as RFC 9110's qvalue has.

## Try it without Docker

```bash
cc -O2 -o bf2c bf2c.c && ./bf2c < pot.bf > pot.c
cc -O2 -static -nostdlib -fno-pie -no-pie -fno-stack-protector -o pot pot.c
printf 'BREW /pot-3 HTTP/1.1\r\nAccept-Additions: Skim;q=0.5, Whisky, Vanilla;q=0.8\r\nContent-Length: 5\r\n\r\nstart' | ./pot
```
