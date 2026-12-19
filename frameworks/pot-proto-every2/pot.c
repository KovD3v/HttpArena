// Measurement prototype only: an HTCPCP pot in C with two I/O engines, to find which one the
// COBOL pot should use. Not an entry. pot <epoll|uring> [pin] [defer]
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/io_uring.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <unistd.h>

static const char *MENU[14] = {"Cream", "Half-and-half", "Whole-milk", "Part-Skim", "Skim", "Non-Dairy", "Vanilla",
                               "Almond", "Raspberry", "Chocolate", "Whisky", "Rum", "Kahlua", "Aquavit"};
static const char *SCHEMES[23] = {"koffie", "q%C3%A6hv%C3%A6", "%D9%82%D9%87%D9%88%D8%A9", "akeita", "koffee", "kahva",
    "kafe", "caf%C3%E8", "%E5%92%96%E5%95%A1", "kava", "k%C3%A1va", "kaffe", "coffee", "kafo", "kohv", "kahvi",
    "%4Baffee", "%CE%BA%CE%B1%CF%86%CE%AD", "%E0%A4%95%E0%A5%8C%E0%A4%AB%E0%A5%80",
    "%E3%82%B3%E3%83%BC%E3%83%92%E3%83%BC", "%EC%BB%A4%ED%94%BC", "%D0%BA%D0%BE%D1%84%D0%B5",
    "%E0%B8%81%E0%B8%B2%E0%B9%81%E0%B8%9F"};
static const char MENU_BODY[] = "Cream, Half-and-half, Whole-milk, Part-Skim, Skim, Non-Dairy, Vanilla, Almond, Raspberry, Chocolate, Whisky, Rum, Kahlua, Aquavit";

#define RCAP 16384

static int ieq(const char *a, const char *b, int n) { return strncasecmp(a, b, n) == 0; }
static int isows(char c) { return c == ' ' || c == '\t'; }

static char *emit(char *o, const char *status, const char *safe, const char *body, int blen, int close) {
    o += sprintf(o, "HTTP/1.1 %s\r\nContent-Type: text/plain\r\n", status);
    if (safe) o += sprintf(o, "Safe: %s\r\n", safe);
    if (close) o += sprintf(o, "Connection: close\r\n");
    o += sprintf(o, "Content-Length: %d\r\n\r\n", blen);
    memcpy(o, body, blen);
    return o + blen;
}

// pot kind: 'T' teapot, 'C' coffee, 'N' none
static char pot_of(const char *t, int n) {
    const char *p = t; int plen = n;
    if (n == 0) return 'N';
    if (t[0] != '/') {
        const char *c = memchr(t, ':', n);
        if (!c || c + 3 > t + n || c[1] != '/' || c[2] != '/') return 'N';
        int sl = c - t, ok = 0;
        for (int i = 0; i < 23; i++) if ((int)strlen(SCHEMES[i]) == sl && !memcmp(t, SCHEMES[i], sl)) { ok = 1; break; }
        if (!ok) return 'N';
        const char *s = memchr(c + 3, '/', t + n - (c + 3));
        if (!s) return 'N';
        p = s; plen = t + n - s;
    }
    if (plen < 6 || memcmp(p, "/pot-", 5)) return 'N';
    char k = 'T';
    for (int i = 5; i < plen; i++) {
        if (p[i] < '0' || p[i] > '9') return 'N';
        if (p[i] != '0') k = 'C';
    }
    return k;
}

// Answer one request at p (n bytes available). Returns bytes consumed, 0 if incomplete, appends to *o.
static int answer(const char *p, int n, char **o, int *close_after) {
    const char *end = memmem(p, n, "\r\n\r\n", 4);
    if (!end) {
        if (n >= RCAP) { *o = emit(*o, "431 Request Header Fields Too Large", 0, "Request Header Fields Too Large", 31, 1); *close_after = 1; return n; }
        return 0;
    }
    int head = end + 4 - p;
    const char *le = memchr(p, '\r', head);
    const char *sp1 = memchr(p, ' ', le - p);
    if (!sp1) goto bad;
    const char *sp2 = memchr(sp1 + 1, ' ', le - sp1 - 1);
    if (!sp2) goto bad;
    int http10 = 0;
    if (le - sp2 - 1 != 8) goto bad;
    if (!memcmp(sp2 + 1, "HTTP/1.1", 8)) ; else if (!memcmp(sp2 + 1, "HTTP/1.0", 8)) http10 = 1; else goto bad;
    const char *ct = 0; int ctl = 0, cl = -1, keep = 0, cls = 0, te = 0;
    const char *aa[16]; int aal[16], naa = 0;
    const char *l = le + 2;
    while (l < end + 2) {
        const char *e = memchr(l, '\r', end + 2 - l);
        const char *c = memchr(l, ':', e - l);
        if (!c || c == l) goto bad;
        int nl = c - l;
        const char *v = c + 1, *ve = e;
        while (v < ve && isows(*v)) v++;
        while (ve > v && isows(ve[-1])) ve--;
        if (nl == 12 && ieq(l, "Content-Type", 12)) { ct = v; ctl = ve - v; }
        else if (nl == 14 && ieq(l, "Content-Length", 14)) {
            if (ve - v < 1 || ve - v > 9) goto bad;
            int x = 0;
            for (const char *q = v; q < ve; q++) { if (*q < '0' || *q > '9') goto bad; x = x * 10 + (*q - '0'); }
            if (cl >= 0 && cl != x) goto bad;
            cl = x;
        } else if (nl == 16 && ieq(l, "Accept-Additions", 16)) {
            if (naa == 16) goto bad;
            aa[naa] = v; aal[naa++] = ve - v;
        } else if (nl == 10 && ieq(l, "Connection", 10)) {
            if (memmem(v, ve - v, "close", 5) || memmem(v, ve - v, "Close", 5)) cls = 1;
            if (memmem(v, ve - v, "keep-alive", 10) || memmem(v, ve - v, "Keep-Alive", 10)) keep = 1;
        } else if (nl == 17 && ieq(l, "Transfer-Encoding", 17)) te = 1;
        l = e + 2;
    }
    if (te) { *o = emit(*o, "501 Not Implemented", 0, "Not Implemented", 15, 1); *close_after = 1; return n; }
    if (cl < 0) cl = 0;
    if (head + cl > n) {
        if (head + cl > RCAP) { *o = emit(*o, "413 Content Too Large", 0, "Content Too Large", 17, 1); *close_after = 1; return n; }
        return 0;
    }
    if (http10 && !keep) cls = 1;
    *close_after = cls;
    const char *body = p + head;
    char kind = pot_of(sp1 + 1, sp2 - sp1 - 1);
    if (kind == 'N') { *o = emit(*o, "404 Not Found", 0, "Not Found", 9, cls); return head + cl; }
    if (kind == 'T') { *o = emit(*o, "418 I'm a teapot", 0, "short and stout", 15, cls); return head + cl; }
    int ml = sp1 - p;
    if (ml != 4 || (memcmp(p, "BREW", 4) && memcmp(p, "POST", 4))) { *o = emit(*o, "405 Method Not Allowed", 0, "Method Not Allowed", 18, cls); return head + cl; }
    int ctok = 0;
    if (ct) {
        const char *s = memchr(ct, ';', ctl); int tl = s ? s - ct : ctl;
        while (tl > 0 && isows(ct[tl - 1])) tl--;
        if ((tl == 17 && ieq(ct, "message/coffeepot", 17)) || (tl == 30 && ieq(ct, "application/coffee-pot-command", 30))) ctok = 1;
    }
    if (!ctok) { *o = emit(*o, "415 Unsupported Media Type", 0, "Unsupported Media Type", 22, cls); return head + cl; }
    int im[64]; double iq[64]; int ni = 0, off = 0, badq = 0;
    for (int a = 0; a < naa; a++) {
        const char *s = aa[a], *se = aa[a] + aal[a];
        while (s <= se) {
            const char *ie = memchr(s, ',', se - s); if (!ie) ie = se;
            const char *x = s, *xe = ie;
            while (x < xe && isows(*x)) x++;
            while (xe > x && isows(xe[-1])) xe--;
            if (x < xe) {
                const char *ne = memchr(x, ';', xe - x); if (!ne) ne = xe;
                const char *pa = ne;
                while (ne > x && isows(ne[-1])) ne--;
                int m = -1;
                for (int i = 0; i < 14; i++) if ((int)strlen(MENU[i]) == ne - x && !memcmp(x, MENU[i], ne - x)) { m = i; break; }
                if (m < 0) off = 1;
                double q = 1.0;
                while (pa < xe) {
                    const char *ps = pa + 1, *pe = memchr(ps, ';', xe - ps); if (!pe) pe = xe;
                    pa = pe;
                    while (ps < pe && isows(*ps)) ps++;
                    const char *eq = memchr(ps, '=', pe - ps);
                    const char *ke = eq ? eq : pe;
                    while (ke > ps && isows(ke[-1])) ke--;
                    if (ke - ps == 1 && (*ps == 'q' || *ps == 'Q')) {
                        if (!eq) { badq = 1; break; }
                        char tmp[32]; const char *vs = eq + 1, *ve2 = pe;
                        while (vs < ve2 && isows(*vs)) vs++;
                        while (ve2 > vs && isows(ve2[-1])) ve2--;
                        int vl = ve2 - vs; if (vl <= 0 || vl > 30) { badq = 1; break; }
                        memcpy(tmp, vs, vl); tmp[vl] = 0; char *ep;
                        q = strtod(tmp, &ep); if (*ep) { badq = 1; break; }
                        if (q < 0) q = 0;
                    }
                }
                if (m >= 0 && ni < 64) { im[ni] = m; iq[ni++] = q; }
            }
            s = ie + 1;
        }
    }
    if (off) { *o = emit(*o, "406 Not Acceptable", 0, MENU_BODY, sizeof MENU_BODY - 1, cls); return head + cl; }
    if (badq) { *o = emit(*o, "400 Bad Request", 0, "Bad Request", 11, cls); return head + cl; }
    const char *safe = "if-user-awake";
    for (int i = 0; i < ni; i++) if (im[i] >= 10 && iq[i] > 0) safe = "no";
    char b[1024]; int bl = 0;
    if (cl == 4 && !memcmp(body, "stop", 4)) { memcpy(b, "stopped", 7); bl = 7; }
    else if (cl == 5 && !memcmp(body, "start", 5)) {
        int ord[64], k = 0;
        for (int i = 0; i < ni; i++) {
            if (!(iq[i] > 0)) continue;
            int j = k;
            while (j > 0 && iq[ord[j - 1]] < iq[i]) { ord[j] = ord[j - 1]; j--; }
            ord[j] = i; k++;
        }
        if (!k) { memcpy(b, "black", 5); bl = 5; }
        for (int j = 0; j < k; j++) {
            if (j) { b[bl++] = ','; b[bl++] = ' '; }
            int L = strlen(MENU[im[ord[j]]]); memcpy(b + bl, MENU[im[ord[j]]], L); bl += L;
        }
    } else { *o = emit(*o, "400 Bad Request", 0, "Bad Request", 11, cls); return head + cl; }
    *o = emit(*o, "200 OK", safe, b, bl, cls);
    return head + cl;
bad:
    *o = emit(*o, "400 Bad Request", 0, "Bad Request", 11, 1);
    *close_after = 1;
    return n;
}

static int opt_pin, opt_defer, opt_nodelay_listener, opt_et, opt_bufs, opt_rst, opt_once, opt_stats, me_worker, opt_bufsize = 65536, opt_workers, opt_acceptn, opt_sndbuf, opt_rcvbuf, opt_every, loop_n;
static const char *opt_cc;
static long st_req, st_conn, st_wait, st_ev;

static int listener(void) {
    int one = 1;
    int fd = socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK, 0);
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, 4);
    setsockopt(fd, SOL_SOCKET, SO_REUSEPORT, &one, 4);
    if (opt_nodelay_listener) setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, 4);
    if (opt_defer) { int s = 1; setsockopt(fd, IPPROTO_TCP, TCP_DEFER_ACCEPT, &s, 4); }
    if (opt_cc && setsockopt(fd, IPPROTO_TCP, TCP_CONGESTION, opt_cc, strlen(opt_cc)) < 0) perror("TCP_CONGESTION");
    if (opt_sndbuf) setsockopt(fd, SOL_SOCKET, SO_SNDBUF, &opt_sndbuf, 4);
    if (opt_rcvbuf) setsockopt(fd, SOL_SOCKET, SO_RCVBUF, &opt_rcvbuf, 4);
    if (opt_bufs) { int b = opt_bufsize; setsockopt(fd, SOL_SOCKET, SO_SNDBUF, &b, 4); setsockopt(fd, SOL_SOCKET, SO_RCVBUF, &b, 4); }
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(8080)};
    if (bind(fd, (void *)&a, sizeof a) < 0) { perror("bind"); exit(1); }
    if (listen(fd, 65535) < 0) { perror("listen"); exit(1); }
    return fd;
}

// ── epoll ────────────────────────────────────────────────────────────────────
#define MAXFD 65536
struct econn { char *in; int inlen; char *out; int outlen, outoff; char closing; };
static struct econn ec[MAXFD];
static char rbuf[RCAP], wbuf[1 << 17];

static void eclose(int fd) {
    close(fd);
    free(ec[fd].in); free(ec[fd].out);
    memset(&ec[fd], 0, sizeof ec[fd]);
}

#include <sys/resource.h>
#include <time.h>
static void stats_tick(void) {
    static time_t last; static long lr, lc, lw, le; static struct rusage lu;
    time_t now = time(0);
    if (now - last < 5) return;
    struct rusage u; getrusage(RUSAGE_SELF, &u);
    if (last) {
        double ut = (u.ru_utime.tv_sec - lu.ru_utime.tv_sec) + (u.ru_utime.tv_usec - lu.ru_utime.tv_usec) / 1e6;
        double sy = (u.ru_stime.tv_sec - lu.ru_stime.tv_sec) + (u.ru_stime.tv_usec - lu.ru_stime.tv_usec) / 1e6;
        long dr = st_req - lr;
        fprintf(stderr, "stats w0: %lds req=%ld conn=%ld waits=%ld ev/wait=%.1f user=%.2fs sys=%.2fs us/req user=%.2f sys=%.2f nvcsw=%ld nivcsw=%ld\n",
            (long)(now - last), dr, st_conn - lc, st_wait - lw, (st_wait - lw) ? (double)(st_ev - le) / (st_wait - lw) : 0,
            ut, sy, dr ? ut * 1e6 / dr : 0, dr ? sy * 1e6 / dr : 0, u.ru_nvcsw - lu.ru_nvcsw, u.ru_nivcsw - lu.ru_nivcsw);
    }
    last = now; lr = st_req; lc = st_conn; lw = st_wait; le = st_ev; lu = u;
}
static void serve_epoll(void) {
    int lfd = listener(), ep = epoll_create1(0), one = 1;
    struct epoll_event ev = {.events = EPOLLIN, .data.fd = lfd}, evs[512];
    epoll_ctl(ep, EPOLL_CTL_ADD, lfd, &ev);
    for (;;) {
        int n = epoll_wait(ep, evs, 512, -1);
        st_wait++; loop_n++; if (n > 0) st_ev += n;
        if (opt_stats && me_worker == 0) stats_tick();
        for (int i = 0; i < n; i++) {
            int fd = evs[i].data.fd;
            if (fd == lfd) {
                int accepted = 0;
                if (opt_every > 1 && (loop_n % opt_every) != 0) continue;
                for (;;) {
                    int c = accept4(lfd, 0, 0, SOCK_NONBLOCK);
                    if (c < 0) break;
                    if (c >= MAXFD) { close(c); continue; }
                    if (!opt_nodelay_listener) setsockopt(c, IPPROTO_TCP, TCP_NODELAY, &one, 4);
                    ev.events = EPOLLIN | (opt_et ? EPOLLET : 0); ev.data.fd = c;
                    epoll_ctl(ep, EPOLL_CTL_ADD, c, &ev);
                    st_conn++;
                    if (opt_once) break;
                    if (opt_acceptn && ++accepted >= opt_acceptn) break;
                }
                continue;
            }
            struct econn *k = &ec[fd];
            if (k->outlen) {   // writable again
                int s = send(fd, k->out + k->outoff, k->outlen - k->outoff, MSG_NOSIGNAL);
                if (s < 0 && errno != EAGAIN) { eclose(fd); continue; }
                if (s > 0) k->outoff += s;
                if (k->outoff < k->outlen) continue;
                k->outlen = k->outoff = 0;
                if (k->closing) { eclose(fd); continue; }
                ev.events = EPOLLIN | (opt_et ? EPOLLET : 0); ev.data.fd = fd; epoll_ctl(ep, EPOLL_CTL_MOD, fd, &ev);
                continue;
            }
            int have = k->inlen;
            if (have) memcpy(rbuf, k->in, have);
            int r = recv(fd, rbuf + have, RCAP - have, 0);
            if (r <= 0) {
                if (r < 0 && errno == EAGAIN) continue;
                if (r == 0 && opt_rst && !k->outlen) { struct linger lg = {1, 0}; setsockopt(fd, SOL_SOCKET, SO_LINGER, &lg, sizeof lg); }
                eclose(fd); continue;
            }
            st_req++;
            have += r;
            char *o = wbuf; int pos = 0, cls = 0;
            while (pos < have && !cls && o - wbuf < (1 << 16)) {
                int used = answer(rbuf + pos, have - pos, &o, &cls);
                if (!used) break;
                pos += used;
            }
            k->inlen = 0;
            if (!cls && pos < have) {
                if (!k->in) k->in = malloc(RCAP);
                memcpy(k->in, rbuf + pos, have - pos); k->inlen = have - pos;
            }
            int wl = o - wbuf, s = wl ? send(fd, wbuf, wl, MSG_NOSIGNAL) : 0;
            if (s < 0 && errno != EAGAIN) { eclose(fd); continue; }
            if (s < 0) s = 0;
            if (s < wl) {
                if (!k->out) k->out = malloc(1 << 17);
                memcpy(k->out, wbuf + s, wl - s); k->outlen = wl - s; k->outoff = 0; k->closing = cls;
                ev.events = EPOLLOUT | (opt_et ? EPOLLET : 0); ev.data.fd = fd; epoll_ctl(ep, EPOLL_CTL_MOD, fd, &ev);
            } else if (cls) eclose(fd);
        }
    }
}

// ── io_uring ─────────────────────────────────────────────────────────────────
#define SQN 4096
#define CQN 16384
static int NBUF = 512, BUFSZ = 2048, OBSZ = 65536, opt_acconce, accept_pending;
enum { T_ACCEPT = 0, T_RECV = 1, T_SEND = 2, T_CLOSE = 3 };
static int rfd;
static unsigned *sq_head, *sq_tail, sq_mask, *cq_head, *cq_tail, cq_mask, sq_local;
static struct io_uring_sqe *sqes;
static struct io_uring_cqe *cqes;
static struct io_uring_buf_ring *br;
static char *bufs;
static unsigned short br_tail;
static int lfd_u;
struct uconn { char *in; int inlen; char *ob[2]; int oblen[2]; int acc; char sending, recving, closing; };
static struct uconn uc[MAXFD];

static int enter(unsigned sub, unsigned minc, unsigned fl) {
    return syscall(__NR_io_uring_enter, rfd, sub, minc, fl, NULL, 0);
}
static struct io_uring_sqe *sqe(void) {
    if (sq_local - *sq_head >= SQN) { __atomic_store_n(sq_tail, sq_local, __ATOMIC_RELEASE); enter(sq_local - *sq_head, 0, 0); }
    struct io_uring_sqe *s = &sqes[sq_local & sq_mask];
    memset(s, 0, sizeof *s);
    sq_local++;
    return s;
}
static void arm_accept(void) {
    struct io_uring_sqe *s = sqe();
    s->opcode = IORING_OP_ACCEPT; s->fd = lfd_u; s->ioprio = opt_acconce ? 0 : IORING_ACCEPT_MULTISHOT; s->user_data = T_ACCEPT;
    accept_pending = 1;
}
static void arm_recv(int fd) {
    struct io_uring_sqe *s = sqe();
    s->opcode = IORING_OP_RECV; s->fd = fd; s->ioprio = IORING_RECV_MULTISHOT; s->flags = IOSQE_BUFFER_SELECT;
    s->buf_group = 0; s->user_data = ((uint64_t)fd << 2) | T_RECV;
    uc[fd].recving = 1;
}
static void send_out(int fd) {
    struct uconn *k = &uc[fd];
    struct io_uring_sqe *s = sqe();
    s->opcode = IORING_OP_SEND; s->fd = fd; s->addr = (uint64_t)k->ob[k->acc]; s->len = k->oblen[k->acc];
    s->msg_flags = MSG_WAITALL | MSG_NOSIGNAL; s->user_data = ((uint64_t)fd << 2) | T_SEND;
    k->sending = 1; k->acc ^= 1; k->oblen[k->acc] = 0;
}
static void uclose(int fd) {
    struct uconn *k = &uc[fd];
    struct io_uring_sqe *s = sqe();
    s->opcode = IORING_OP_CLOSE; s->fd = fd; s->user_data = ((uint64_t)fd << 2) | T_CLOSE;
    char *o0 = k->ob[0], *o1 = k->ob[1], *in = k->in;
    memset(k, 0, sizeof *k);
    k->ob[0] = o0; k->ob[1] = o1; k->in = in;   /* kept for the next connection on this descriptor */
}
static void give_buf(int bid) {
    struct io_uring_buf *b = &br->bufs[br_tail & (NBUF - 1)];
    b->addr = (uint64_t)(bufs + (size_t)bid * BUFSZ); b->len = BUFSZ; b->bid = bid;
    br_tail++;
    __atomic_store_n(&br->tail, br_tail, __ATOMIC_RELEASE);
}
// parse what is in (p, n); returns bytes used
static int uparse(int fd, const char *p, int n) {
    struct uconn *k = &uc[fd];
    int pos = 0, cls = 0;
    if (!k->ob[0]) { k->ob[0] = malloc(OBSZ); k->ob[1] = malloc(OBSZ); }
    while (pos < n && !k->closing) {
        if (k->oblen[k->acc] > OBSZ - 1500) break;   // backpressure: leave the rest
        char *o = k->ob[k->acc] + k->oblen[k->acc];
        int used = answer(p + pos, n - pos, &o, &cls);
        if (!used) break;
        k->oblen[k->acc] = o - k->ob[k->acc];
        pos += used;
        if (cls) k->closing = 1;
    }
    return pos;
}
static void uflush(int fd) {
    struct uconn *k = &uc[fd];
    if (!k->sending && k->oblen[k->acc]) send_out(fd);
    if (k->closing && !k->sending && !k->recving) uclose(fd);
    else if (k->closing && k->recving && !k->sending) { struct io_uring_sqe *s = sqe(); s->opcode = IORING_OP_SHUTDOWN; s->fd = fd; s->len = SHUT_RDWR; s->user_data = ((uint64_t)fd << 2) | T_CLOSE; }
}
static void consume(int fd, const char *data, int n) {
    struct uconn *k = &uc[fd];
    if (k->closing) return;
    if (k->inlen) {
        if (k->inlen + n > RCAP + BUFSZ) { k->closing = 1; return; }
        memcpy(k->in + k->inlen, data, n); k->inlen += n;
        int used = uparse(fd, k->in, k->inlen);
        memmove(k->in, k->in + used, k->inlen - used); k->inlen -= used;
    } else {
        int used = uparse(fd, data, n);
        if (used < n && !k->closing) {
            if (!k->in) k->in = malloc(RCAP + BUFSZ * 2);
            memcpy(k->in, data + used, n - used); k->inlen = n - used;
        }
    }
}
static void serve_uring(void) {
    struct io_uring_params pr; memset(&pr, 0, sizeof pr);
    pr.flags = IORING_SETUP_SINGLE_ISSUER | IORING_SETUP_DEFER_TASKRUN | IORING_SETUP_CQSIZE | IORING_SETUP_SUBMIT_ALL | IORING_SETUP_NO_SQARRAY;
    pr.cq_entries = CQN;
    rfd = syscall(__NR_io_uring_setup, SQN, &pr);
    if (rfd < 0) { perror("io_uring_setup"); exit(1); }
    size_t sz = pr.cq_off.cqes + pr.cq_entries * sizeof(struct io_uring_cqe);
    size_t ssz = pr.sq_off.array + pr.sq_entries * sizeof(unsigned);
    if (ssz > sz) sz = ssz;
    char *ring = mmap(0, sz, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_POPULATE, rfd, IORING_OFF_SQ_RING);
    sqes = mmap(0, pr.sq_entries * sizeof(struct io_uring_sqe), PROT_READ | PROT_WRITE, MAP_SHARED | MAP_POPULATE, rfd, IORING_OFF_SQES);
    if (ring == MAP_FAILED || sqes == MAP_FAILED) { perror("mmap"); exit(1); }
    sq_head = (unsigned *)(ring + pr.sq_off.head); sq_tail = (unsigned *)(ring + pr.sq_off.tail);
    sq_mask = *(unsigned *)(ring + pr.sq_off.ring_mask);
    cq_head = (unsigned *)(ring + pr.cq_off.head); cq_tail = (unsigned *)(ring + pr.cq_off.tail);
    cq_mask = *(unsigned *)(ring + pr.cq_off.ring_mask);
    cqes = (struct io_uring_cqe *)(ring + pr.cq_off.cqes);
    sq_local = *sq_tail;
    br = mmap(0, NBUF * sizeof(struct io_uring_buf), PROT_READ | PROT_WRITE, MAP_ANONYMOUS | MAP_PRIVATE | MAP_POPULATE, -1, 0);
    bufs = mmap(0, (size_t)NBUF * BUFSZ, PROT_READ | PROT_WRITE, MAP_ANONYMOUS | MAP_PRIVATE | MAP_POPULATE, -1, 0);
    struct io_uring_buf_reg reg = {.ring_addr = (uint64_t)br, .ring_entries = NBUF, .bgid = 0};
    if (syscall(__NR_io_uring_register, rfd, IORING_REGISTER_PBUF_RING, &reg, 1) < 0) { perror("pbuf"); exit(1); }
    for (int i = 0; i < NBUF; i++) give_buf(i);
    lfd_u = listener();
    arm_accept();
    int one = 1;
    for (;;) {
        if (opt_acconce && !accept_pending) arm_accept();
        __atomic_store_n(sq_tail, sq_local, __ATOMIC_RELEASE);
        int r = enter(sq_local - *sq_head, 1, IORING_ENTER_GETEVENTS);
        if (r < 0 && errno != EINTR && errno != EBUSY && errno != ETIME) { perror("enter"); exit(1); }
        unsigned h = *cq_head, t = __atomic_load_n(cq_tail, __ATOMIC_ACQUIRE);
        st_wait++; st_ev += t - h;
        if (opt_stats && me_worker == 0) stats_tick();
        for (; h != t; h++) {
            struct io_uring_cqe *c = &cqes[h & cq_mask];
            int type = c->user_data & 3, fd = c->user_data >> 2, res = c->res;
            unsigned fl = c->flags;
            switch (type) {
            case T_ACCEPT:
                if (res >= 0) {
                    if (res >= MAXFD) { close(res); break; }
                    if (!opt_nodelay_listener) setsockopt(res, IPPROTO_TCP, TCP_NODELAY, &one, 4);
                    st_conn++;
                    arm_recv(res);
                }
                if (!(fl & IORING_CQE_F_MORE)) { accept_pending = 0; if (!opt_acconce) arm_accept(); }
                break;
            case T_RECV: {
                struct uconn *k = &uc[fd];
                if (res > 0) {
                    st_req++;
                    int bid = fl >> IORING_CQE_BUFFER_SHIFT;
                    consume(fd, bufs + (size_t)bid * BUFSZ, res);
                    give_buf(bid);
                    if (!(fl & IORING_CQE_F_MORE)) { k->recving = 0; if (!k->closing) arm_recv(fd); }
                } else {
                    if (fl & IORING_CQE_F_BUFFER) give_buf(fl >> IORING_CQE_BUFFER_SHIFT);
                    if (!(fl & IORING_CQE_F_MORE)) k->recving = 0;
                    if (res == -ENOBUFS && !k->closing) { arm_recv(fd); break; }
                    k->closing = 1;
                }
                uflush(fd);
                break;
            }
            case T_SEND: {
                struct uconn *k = &uc[fd];
                k->sending = 0;
                if (res < 0) k->closing = 1;
                if (!k->closing && k->inlen) {   // parse what backpressure left
                    int used = uparse(fd, k->in, k->inlen);
                    memmove(k->in, k->in + used, k->inlen - used); k->inlen -= used;
                }
                uflush(fd);
                break;
            }
            default: break;
            }
        }
        __atomic_store_n(cq_head, h, __ATOMIC_RELEASE);
    }
}

int main(int argc, char **argv) {
    const char *mode = argc > 1 ? argv[1] : "epoll";
    for (int i = 2; i < argc; i++) {
        if (!strcmp(argv[i], "pin")) opt_pin = 1;
        if (!strcmp(argv[i], "defer")) opt_defer = 1;
        if (!strcmp(argv[i], "nodelay-listener") || !strcmp(argv[i], "lnodelay")) opt_nodelay_listener = 1;
        if (!strcmp(argv[i], "et")) opt_et = 1;
        if (!strcmp(argv[i], "bufs")) opt_bufs = 1;
        if (!strcmp(argv[i], "rst")) opt_rst = 1;
        if (!strcmp(argv[i], "once")) opt_once = 1;
        if (!strcmp(argv[i], "stats")) opt_stats = 1;
        if (!strncmp(argv[i], "bufsize=", 8)) { opt_bufs = 1; opt_bufsize = atoi(argv[i] + 8); }
        if (!strncmp(argv[i], "workers=", 8)) opt_workers = atoi(argv[i] + 8);
        if (!strncmp(argv[i], "acceptn=", 8)) opt_acceptn = atoi(argv[i] + 8);
        if (!strncmp(argv[i], "cc=", 3)) opt_cc = argv[i] + 3;
        if (!strncmp(argv[i], "nbuf=", 5)) NBUF = atoi(argv[i] + 5);
        if (!strncmp(argv[i], "bufsz=", 6)) BUFSZ = atoi(argv[i] + 6);
        if (!strncmp(argv[i], "obsz=", 5)) OBSZ = atoi(argv[i] + 5);
        if (!strcmp(argv[i], "acconce")) opt_acconce = 1;
        if (!strncmp(argv[i], "sndbuf=", 7)) opt_sndbuf = atoi(argv[i] + 7);
        if (!strncmp(argv[i], "every=", 6)) opt_every = atoi(argv[i] + 6);
        if (!strncmp(argv[i], "rcvbuf=", 7)) opt_rcvbuf = atoi(argv[i] + 7);
    }
    cpu_set_t set; CPU_ZERO(&set); sched_getaffinity(0, sizeof set, &set);
    int cpus[1024], n = 0;
    for (int i = 0; i < 1024; i++) if (CPU_ISSET(i, &set)) cpus[n++] = i;
    int me = 0;
    if (opt_workers > 0 && opt_workers < n) n = opt_workers;
    for (int i = 1; i < n; i++) if (fork() == 0) { me = i; break; }
    me_worker = me;
    if (me == 0) { fprintf(stderr, "pot-proto: %s, %d processes:", mode, n); for (int i = 2; i < argc; i++) fprintf(stderr, " %s", argv[i]); fprintf(stderr, "\n"); }
    if (opt_pin) { CPU_ZERO(&set); CPU_SET(cpus[me], &set); sched_setaffinity(0, sizeof set, &set); }
    if (!strcmp(mode, "uring")) serve_uring(); else serve_epoll();
    return 0;
}
