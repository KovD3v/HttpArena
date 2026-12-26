/* json_post.c: POST /json?k=<k> on the muro-http HttpArena entry.
   The body is parsed as strict JSON (RFC 8259) into a document that
   owns every key and string. Every array is reversed and then rotated
   right by k modulo its length. Arrays shorter than two elements stay
   as they are. Parsing, reordering and writing use heap stacks, so a
   deep document does not grow the C stack. */
#include "json_post.h"

#include <errno.h>
#include <inttypes.h>
#include <locale.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Ulf Adams' Ryu, Apache-2.0 or Boost-1.0. Shortest round-trip
   conversion both ways. s2d rejects a mantissa longer than 17
   digits and jp_parse_f64 then uses strtod. */
#define NDEBUG
#include "ryu/d2s.c"
#include "ryu/s2d.c"
#undef NDEBUG

#define JP_BODY_MAX (1024u * 1024u)
/* A buffered reply has to fit in the host write buffer (69632) with
   the status line and headers. Larger bodies are pulled. */
#define JP_INLINE_MAX 60000u
#define JP_OUT_MAX (16u * 1024u * 1024u)
#define JP_DEPTH_MAX 1048576u

static const char JP_JSON_HDR[] = "Content-Type: application/json\r\n";
static const char JP_TEXT_HDR[] = "Content-Type: text/plain\r\n";

enum {
  JP_NULL = 1,
  JP_BOOL,
  JP_INT,
  JP_REAL,
  JP_STR,
  JP_ARR,
  JP_OBJ
};

enum { JP_EXP_VAL = 1, JP_EXP_SEP, JP_EXP_KEY, JP_EXP_COLON };

typedef struct JpVal JpVal;
typedef struct JpPair JpPair;

struct JpPair {
  char *key;
  uint32_t key_n;
  JpVal *val;
};

struct JpVal {
  uint8_t kind;
  uint8_t b;
  uint32_t n;
  union {
    int64_t i;
    double d;
    char *s;
    JpVal **items;
    JpPair *pairs;
  } u;
};

typedef struct JpChunk {
  struct JpChunk *next;
  size_t used;
  size_t cap;
  unsigned char buf[];
} JpChunk;

typedef struct JpArena {
  JpChunk *head;
} JpArena;

typedef struct JpFrame {
  JpVal *box;
  uint32_t cap;
  int expect;
  char *key;
  uint32_t key_n;
  uint32_t *hash;
  uint32_t hmask;
  uint32_t hcount;
} JpFrame;

typedef struct JpDoc {
  JpArena arena;
  JpFrame *stack;
  size_t sp;
  size_t scap;
  char *tmp;
  size_t tmp_n;
  size_t tmp_cap;
} JpDoc;

typedef struct JpBuf {
  uint8_t *p;
  size_t n;
  size_t cap;
} JpBuf;

typedef struct JpOut {
  uint8_t *buf;
  size_t len;
  size_t cap;
  size_t off;
} JpOut;

/* One spare reply buffer. A re-entered call allocates its own, and
   pull_end returns whichever finishes first. Buffers past 256 KiB
   (the 1 MiB validation body) are freed so they do not stick. */
static uint8_t *jp_out_spare;
static size_t jp_out_spare_cap;

static void jp_out_recycle(uint8_t *p, size_t cap) {
  if (!p) return;
  if (cap == 0 || cap > 256u * 1024u) {
    free(p);
    return;
  }
  if (!jp_out_spare) {
    jp_out_spare = p;
    jp_out_spare_cap = cap;
    return;
  }
  if (cap > jp_out_spare_cap) {
    free(jp_out_spare);
    jp_out_spare = p;
    jp_out_spare_cap = cap;
    return;
  }
  free(p);
}

static void jp_out_take(JpBuf *b) {
  b->p = jp_out_spare;
  b->cap = jp_out_spare ? jp_out_spare_cap : 0;
  b->n = 0;
  jp_out_spare = NULL;
  jp_out_spare_cap = 0;
}

typedef struct JpSFrame {
  JpVal *v;
  uint32_t idx;
  uint8_t phase;
} JpSFrame;

static int jp_text(MuroHttpResponse *resp, int status, const char *reason, const char *body) {
  resp->status = status;
  resp->reason = reason;
  resp->reason_len = strlen(reason);
  resp->headers = JP_TEXT_HDR;
  resp->headers_len = sizeof JP_TEXT_HDR - 1;
  resp->body = (const uint8_t *)body;
  resp->body_len = strlen(body);
  return 0;
}

/* One worker is one process, and a body read can re-enter the handler.
   Spare chunks stay with whichever call is not using them. */
enum { JP_CHUNK0 = 128 * 1024, JP_SPARE_MAX = 4, JP_SPARE_KEEP = 1024 * 1024 };

static JpChunk *jp_spare;
static int jp_spare_n;

static JpChunk *jp_chunk_new(size_t cap) {
  JpChunk **pp = &jp_spare;
  JpChunk *c;
  while (*pp) {
    c = *pp;
    if (c->cap >= cap) {
      *pp = c->next;
      jp_spare_n--;
      c->next = NULL;
      c->used = 0;
      return c;
    }
    pp = &c->next;
  }
  if (cap > SIZE_MAX - sizeof(JpChunk) - 8u) return NULL;
  c = malloc(sizeof(JpChunk) + cap + 8u);
  if (!c) return NULL;
  c->next = NULL;
  c->cap = cap + 8u;
  c->used = 0;
  return c;
}

static void *jp_arena_alloc(JpArena *a, size_t n) {
  JpChunk *c;
  size_t off;
  size_t cap;
  if (n == 0) n = 1;
  if (n > SIZE_MAX / 2) return NULL;
  c = a->head;
  if (c) {
    off = (c->used + 7u) & ~(size_t)7u;
    if (off <= c->cap && n <= c->cap - off) {
      void *p = c->buf + off;
      c->used = off + n;
      return p;
    }
  }
  cap = JP_CHUNK0;
  if (n > cap) cap = n;
  c = jp_chunk_new(cap);
  if (!c) return NULL;
  c->next = a->head;
  c->used = n;
  a->head = c;
  return c->buf;
}

static void jp_arena_free(JpArena *a) {
  JpChunk *c = a->head;
  while (c) {
    JpChunk *next = c->next;
    c->used = 0;
    c->next = NULL;
    if (jp_spare_n < JP_SPARE_MAX && c->cap <= JP_SPARE_KEEP) {
      c->next = jp_spare;
      jp_spare = c;
      jp_spare_n++;
    } else {
      free(c);
    }
    c = next;
  }
  a->head = NULL;
}

static void jp_doc_free(JpDoc *d) {
  jp_arena_free(&d->arena);
  free(d->stack);
  free(d->tmp);
  d->stack = NULL;
  d->tmp = NULL;
  d->sp = 0;
  d->scap = 0;
  d->tmp_n = 0;
  d->tmp_cap = 0;
}

static JpVal *jp_new_val(JpDoc *d, int kind) {
  JpVal *v = jp_arena_alloc(&d->arena, sizeof *v);
  if (!v) return NULL;
  memset(v, 0, sizeof *v);
  v->kind = (uint8_t)kind;
  return v;
}

static int jp_push_box(JpDoc *d, int kind) {
  JpVal *box;
  JpFrame *f;
  if (d->sp >= JP_DEPTH_MAX) return -1;
  box = jp_new_val(d, kind);
  if (!box) return -2;
  if (d->sp == d->scap) {
    size_t nc = d->scap ? d->scap * 2 : 64;
    JpFrame *nf;
    if (nc > JP_DEPTH_MAX) nc = JP_DEPTH_MAX;
    if (nc <= d->sp) return -2;
    nf = realloc(d->stack, nc * sizeof *nf);
    if (!nf) return -2;
    d->stack = nf;
    d->scap = nc;
  }
  f = &d->stack[d->sp++];
  memset(f, 0, sizeof *f);
  f->box = box;
  f->expect = (kind == JP_ARR) ? JP_EXP_VAL : JP_EXP_KEY;
  return 0;
}

static int jp_tmp_reserve(JpDoc *d, size_t need) {
  size_t nc;
  char *np;
  if (need <= d->tmp_cap) return 0;
  if (need > JP_BODY_MAX + 8u) return -1;
  nc = d->tmp_cap ? d->tmp_cap : 64;
  while (nc < need) {
    if (nc > JP_BODY_MAX) {
      nc = JP_BODY_MAX + 8u;
      break;
    }
    if (nc > SIZE_MAX / 2) return -2;
    nc *= 2;
  }
  if (nc < need) return -1;
  np = realloc(d->tmp, nc);
  if (!np) return -2;
  d->tmp = np;
  d->tmp_cap = nc;
  return 0;
}

static int jp_tmp_add(JpDoc *d, unsigned char c) {
  int rc = jp_tmp_reserve(d, d->tmp_n + 1);
  if (rc < 0) return rc;
  d->tmp[d->tmp_n++] = (char)c;
  return 0;
}

static int jp_tmp_append(JpDoc *d, const void *s, size_t n) {
  int rc;
  if (n == 0) return 0;
  if (d->tmp_n > SIZE_MAX - n) return -2;
  rc = jp_tmp_reserve(d, d->tmp_n + n);
  if (rc < 0) return rc;
  memcpy(d->tmp + d->tmp_n, s, n);
  d->tmp_n += n;
  return 0;
}

static int jp_utf8_ok(const char *s, size_t n) {
  size_t i = 0;
  while (i < n) {
    unsigned char c = (unsigned char)s[i];
    size_t need;
    size_t k;
    uint32_t cp;
    if (c <= 0x7Fu) {
      i++;
      continue;
    }
    if (c < 0xC2u || c > 0xF4u) return 0;
    if (c <= 0xDFu) {
      need = 2;
      cp = (uint32_t)c & 0x1Fu;
    } else if (c <= 0xEFu) {
      need = 3;
      cp = (uint32_t)c & 0x0Fu;
    } else {
      need = 4;
      cp = (uint32_t)c & 0x07u;
    }
    if (i + need > n) return 0;
    for (k = 1; k < need; k++) {
      unsigned char cont = (unsigned char)s[i + k];
      if ((cont & 0xC0u) != 0x80u) return 0;
      cp = (cp << 6) | (uint32_t)(cont & 0x3Fu);
    }
    if (need == 2 && cp < 0x80u) return 0;
    if (need == 3 && (cp < 0x800u || (cp >= 0xD800u && cp <= 0xDFFFu))) return 0;
    if (need == 4 && (cp < 0x10000u || cp > 0x10FFFFu)) return 0;
    if (c == 0xE0u && ((unsigned char)s[i + 1] < 0xA0u)) return 0;
    if (c == 0xEDu && ((unsigned char)s[i + 1] > 0x9Fu)) return 0;
    if (c == 0xF0u && ((unsigned char)s[i + 1] < 0x90u)) return 0;
    if (c == 0xF4u && ((unsigned char)s[i + 1] > 0x8Fu)) return 0;
    i += need;
  }
  return 1;
}

static int jp_hex(unsigned char c) {
  if (c >= '0' && c <= '9') return (int)(c - '0');
  if (c >= 'a' && c <= 'f') return (int)(c - 'a') + 10;
  if (c >= 'A' && c <= 'F') return (int)(c - 'A') + 10;
  return -1;
}

static int jp_u4(const uint8_t *p, size_t n, size_t *i, unsigned *cp) {
  unsigned v = 0;
  int k;
  if (*i + 4 > n) return -1;
  for (k = 0; k < 4; k++) {
    int h = jp_hex(p[*i]);
    if (h < 0) return -1;
    *i += 1;
    v = (v << 4) | (unsigned)h;
  }
  *cp = v;
  return 0;
}

static int jp_emit_cp(JpDoc *d, unsigned cp) {
  int rc;
  if (cp > 0x10FFFFu || (cp >= 0xD800u && cp <= 0xDFFFu)) return -1;
  if (cp < 0x80u) return jp_tmp_add(d, (unsigned char)cp);
  if (cp < 0x800u) {
    rc = jp_tmp_add(d, (unsigned char)(0xC0u | (cp >> 6)));
    if (rc < 0) return rc;
    return jp_tmp_add(d, (unsigned char)(0x80u | (cp & 0x3Fu)));
  }
  if (cp < 0x10000u) {
    rc = jp_tmp_add(d, (unsigned char)(0xE0u | (cp >> 12)));
    if (rc < 0) return rc;
    rc = jp_tmp_add(d, (unsigned char)(0x80u | ((cp >> 6) & 0x3Fu)));
    if (rc < 0) return rc;
    return jp_tmp_add(d, (unsigned char)(0x80u | (cp & 0x3Fu)));
  }
  rc = jp_tmp_add(d, (unsigned char)(0xF0u | (cp >> 18)));
  if (rc < 0) return rc;
  rc = jp_tmp_add(d, (unsigned char)(0x80u | ((cp >> 12) & 0x3Fu)));
  if (rc < 0) return rc;
  rc = jp_tmp_add(d, (unsigned char)(0x80u | ((cp >> 6) & 0x3Fu)));
  if (rc < 0) return rc;
  return jp_tmp_add(d, (unsigned char)(0x80u | (cp & 0x3Fu)));
}

/* 0 copied, 1 the string has an escape or a control byte, -1 bad. */
static int jp_take_plain(JpDoc *d, const uint8_t *p, size_t n, size_t *i, char **out,
                         uint32_t *out_n) {
  size_t j = *i;
  int hi = 0;
  while (j < n) {
    unsigned char c = p[j];
    if (c == '"') break;
    if (c == '\\' || c < 0x20) return 1;
    if (c >= 0x80) hi = 1;
    j++;
  }
  if (j >= n) return -1;
  {
    size_t len = j - *i;
    if (len > UINT32_MAX) return -1;
    if (hi && !jp_utf8_ok((const char *)(p + *i), len)) return -1;
    *i = j + 1;
    if (len == 0) {
      *out = NULL;
      *out_n = 0;
      return 0;
    }
    *out = jp_arena_alloc(&d->arena, len);
    if (!*out) return -2;
    memcpy(*out, p + (j - len), len);
    *out_n = (uint32_t)len;
    return 0;
  }
}

static int jp_finish_string(JpDoc *d, char **out, uint32_t *out_n) {
  if (!jp_utf8_ok(d->tmp, d->tmp_n)) return -1;
  if (d->tmp_n > UINT32_MAX) return -1;
  if (d->tmp_n == 0) {
    *out = NULL;
    *out_n = 0;
    return 0;
  }
  *out = jp_arena_alloc(&d->arena, d->tmp_n);
  if (!*out) return -2;
  memcpy(*out, d->tmp, d->tmp_n);
  *out_n = (uint32_t)d->tmp_n;
  return 0;
}

static int jp_take_string(JpDoc *d, const uint8_t *p, size_t n, size_t *i, char **out,
                          uint32_t *out_n) {
  int plain;
  d->tmp_n = 0;
  if (*i >= n || p[*i] != '"') return -1;
  *i += 1;
  plain = jp_take_plain(d, p, n, i, out, out_n);
  if (plain <= 0) return plain;
  while (*i < n) {
    unsigned char c = p[*i];
    int rc;
    size_t run;
    if (c == '"') {
      *i += 1;
      return jp_finish_string(d, out, out_n);
    }
    if (c == '\\') {
      unsigned char e;
      if (*i + 1 >= n) return -1;
      e = p[*i + 1];
      *i += 2;
      if (e == '"' || e == '\\' || e == '/') {
        rc = jp_tmp_add(d, e);
      } else if (e == 'b') {
        rc = jp_tmp_add(d, 0x08);
      } else if (e == 'f') {
        rc = jp_tmp_add(d, 0x0c);
      } else if (e == 'n') {
        rc = jp_tmp_add(d, '\n');
      } else if (e == 'r') {
        rc = jp_tmp_add(d, '\r');
      } else if (e == 't') {
        rc = jp_tmp_add(d, '\t');
      } else if (e == 'u') {
        unsigned cp;
        if (jp_u4(p, n, i, &cp) < 0) return -1;
        if (cp >= 0xD800u && cp <= 0xDBFFu) {
          unsigned lo;
          if (*i + 2 > n || p[*i] != '\\' || p[*i + 1] != 'u') return -1;
          *i += 2;
          if (jp_u4(p, n, i, &lo) < 0 || lo < 0xDC00u || lo > 0xDFFFu) return -1;
          cp = 0x10000u + (((cp - 0xD800u) << 10) | (lo - 0xDC00u));
        } else if (cp >= 0xDC00u && cp <= 0xDFFFu) {
          return -1;
        }
        rc = jp_emit_cp(d, cp);
      } else {
        return -1;
      }
      if (rc < 0) return rc;
      continue;
    }
    if (c < 0x20) return -1;
    run = *i + 1;
    while (run < n) {
      unsigned char dch = p[run];
      if (dch == '"' || dch == '\\' || dch < 0x20) break;
      run++;
    }
    rc = jp_tmp_append(d, p + *i, run - *i);
    if (rc < 0) return rc;
    *i = run;
  }
  return -1;
}

static int jp_parse_i64(const uint8_t *s, size_t n, int64_t *out) {
  size_t i = 0;
  int neg = 0;
  uint64_t v = 0;
  if (!s || n == 0) return -1;
  if (s[0] == '-') {
    neg = 1;
    i = 1;
    if (i == n) return -1;
  }
  if (s[i] == '0') {
    if (i + 1 != n) return -1;
    *out = 0;
    return 0;
  }
  if (s[i] < '1' || s[i] > '9') return -1;
  for (; i < n; i++) {
    unsigned d;
    if (s[i] < '0' || s[i] > '9') return -1;
    d = (unsigned)(s[i] - '0');
    if (v > (UINT64_MAX - d) / 10u) return -1;
    v = v * 10u + d;
  }
  if (!neg) {
    if (v > (uint64_t)INT64_MAX) return -1;
    *out = (int64_t)v;
    return 0;
  }
  if (v > (uint64_t)INT64_MAX + 1u) return -1;
  if (v == (uint64_t)INT64_MAX + 1u) *out = INT64_MIN;
  else *out = -(int64_t)v;
  return 0;
}

static locale_t jp_c_locale(void) {
  static locale_t loc;
  static int ready;
  if (!ready) {
    loc = newlocale(LC_NUMERIC_MASK, "C", (locale_t)0);
    ready = 1;
  }
  return loc;
}

static int jp_parse_f64_slow(const uint8_t *s, size_t n, double *out) {
  char stack[128];
  char *heap = NULL;
  char *use;
  char *end = NULL;
  locale_t loc;
  double d;
  int rc = -1;
  if (n == 0 || n > JP_BODY_MAX) return -1;
  if (n < sizeof stack) {
    memcpy(stack, s, n);
    stack[n] = 0;
    use = stack;
  } else {
    heap = malloc(n + 1);
    if (!heap) return -2;
    memcpy(heap, s, n);
    heap[n] = 0;
    use = heap;
  }
  errno = 0;
  loc = jp_c_locale();
  d = loc ? strtod_l(use, &end, loc) : strtod(use, &end);
  if (end && (size_t)(end - use) == n && errno == 0 && isfinite(d)) {
    *out = d;
    rc = 0;
  }
  free(heap);
  return rc;
}

static int jp_parse_f64(const uint8_t *s, size_t n, double *out) {
  double d = 0;
  enum Status st;
  if (n == 0 || n > JP_BODY_MAX || n > 2147483647u) return -1;
  st = s2d_n((const char *)s, (int)n, &d);
  if (st == SUCCESS) {
    if (!isfinite(d)) return -1;
    *out = d;
    return 0;
  }
  return jp_parse_f64_slow(s, n, out);
}

static int jp_parse_number(JpDoc *d, const uint8_t *p, size_t n, size_t *i, JpVal **out) {
  size_t start;
  int real = 0;
  JpVal *v;
  int rc;
  if (*i >= n) return -1;
  start = *i;
  if (p[*i] == '-') {
    *i += 1;
    if (*i >= n) return -1;
  }
  if (p[*i] == '0') {
    *i += 1;
  } else if (p[*i] >= '1' && p[*i] <= '9') {
    while (*i < n && p[*i] >= '0' && p[*i] <= '9') *i += 1;
  } else {
    return -1;
  }
  if (*i < n && p[*i] == '.') {
    size_t frac;
    real = 1;
    *i += 1;
    frac = *i;
    while (*i < n && p[*i] >= '0' && p[*i] <= '9') *i += 1;
    if (frac == *i) return -1;
  }
  if (*i < n && (p[*i] == 'e' || p[*i] == 'E')) {
    size_t expd;
    real = 1;
    *i += 1;
    if (*i < n && (p[*i] == '+' || p[*i] == '-')) *i += 1;
    expd = *i;
    while (*i < n && p[*i] >= '0' && p[*i] <= '9') *i += 1;
    if (expd == *i) return -1;
  }
  v = jp_new_val(d, real ? JP_REAL : JP_INT);
  if (!v) return -2;
  if (!real) {
    rc = jp_parse_i64(p + start, *i - start, &v->u.i);
    if (rc < 0) return -1;
  } else {
    rc = jp_parse_f64(p + start, *i - start, &v->u.d);
    if (rc < 0) return rc;
  }
  *out = v;
  return 0;
}

static int jp_scalar(JpDoc *d, const uint8_t *p, size_t n, size_t *i, JpVal **out) {
  JpVal *v;
  int rc;
  unsigned char c;
  if (*i >= n) return -1;
  c = p[*i];
  if (c == '"') {
    char *s = NULL;
    uint32_t sn = 0;
    rc = jp_take_string(d, p, n, i, &s, &sn);
    if (rc < 0) return rc;
    v = jp_new_val(d, JP_STR);
    if (!v) return -2;
    v->u.s = s;
    v->n = sn;
    *out = v;
    return 0;
  }
  if (c == '-' || (c >= '0' && c <= '9')) return jp_parse_number(d, p, n, i, out);
  if (c == 't' && *i + 4 <= n && memcmp(p + *i, "true", 4) == 0) {
    *i += 4;
    v = jp_new_val(d, JP_BOOL);
    if (!v) return -2;
    v->b = 1;
    *out = v;
    return 0;
  }
  if (c == 'f' && *i + 5 <= n && memcmp(p + *i, "false", 5) == 0) {
    *i += 5;
    v = jp_new_val(d, JP_BOOL);
    if (!v) return -2;
    v->b = 0;
    *out = v;
    return 0;
  }
  if (c == 'n' && *i + 4 <= n && memcmp(p + *i, "null", 4) == 0) {
    *i += 4;
    v = jp_new_val(d, JP_NULL);
    if (!v) return -2;
    *out = v;
    return 0;
  }
  return -1;
}

static uint32_t jp_hash_bytes(const char *s, uint32_t n) {
  uint32_t h = 2166136261u;
  uint32_t i;
  for (i = 0; i < n; i++) {
    h ^= (unsigned char)s[i];
    h *= 16777619u;
  }
  return h;
}

static int jp_hash_add(JpDoc *d, JpFrame *f, uint32_t idx) {
  JpPair *pair = &f->box->u.pairs[idx];
  uint32_t size;
  uint32_t slot;
  uint32_t j;
  if (!f->hash || f->hcount >= (f->hmask + 1u) / 2u) {
    uint32_t nsize = f->hash ? (f->hmask + 1u) * 2u : 8u;
    uint32_t *nh;
    uint32_t i;
    if (f->hash && nsize < f->hmask + 1u) return -2;
    nh = jp_arena_alloc(&d->arena, (size_t)nsize * sizeof *nh);
    if (!nh) return -2;
    memset(nh, 0, (size_t)nsize * sizeof *nh);
    if (f->hash) {
      for (i = 0; i <= f->hmask; i++) {
        uint32_t e = f->hash[i];
        uint32_t hs;
        uint32_t k;
        JpPair *old;
        if (!e) continue;
        old = &f->box->u.pairs[e - 1u];
        hs = jp_hash_bytes(old->key, old->key_n) & (nsize - 1u);
        for (k = 0; k < nsize; k++) {
          uint32_t at = (hs + k) & (nsize - 1u);
          if (!nh[at]) {
            nh[at] = e;
            break;
          }
        }
      }
    }
    f->hash = nh;
    f->hmask = nsize - 1u;
  }
  size = f->hmask + 1u;
  slot = jp_hash_bytes(pair->key, pair->key_n) & f->hmask;
  for (j = 0; j < size; j++) {
    uint32_t at = (slot + j) & f->hmask;
    uint32_t e = f->hash[at];
    JpPair *old;
    if (!e) {
      f->hash[at] = idx + 1u;
      f->hcount++;
      return 0;
    }
    old = &f->box->u.pairs[e - 1u];
    if (old->key_n == pair->key_n &&
        (pair->key_n == 0 || memcmp(old->key, pair->key, pair->key_n) == 0))
      return -1;
  }
  return -2;
}

static int jp_arr_add(JpDoc *d, JpFrame *f, JpVal *v) {
  if (f->box->n == UINT32_MAX) return -1;
  if (f->box->n == f->cap) {
    uint32_t nc = f->cap ? f->cap * 2u : 4u;
    JpVal **items;
    if (nc < f->cap) return -2;
    items = jp_arena_alloc(&d->arena, (size_t)nc * sizeof *items);
    if (!items) return -2;
    if (f->box->n) memcpy(items, f->box->u.items, (size_t)f->box->n * sizeof *items);
    f->box->u.items = items;
    f->cap = nc;
  }
  f->box->u.items[f->box->n++] = v;
  f->expect = JP_EXP_SEP;
  return 0;
}

static int jp_obj_add(JpDoc *d, JpFrame *f, JpVal *v) {
  uint32_t idx;
  int hr = 0;
  if (f->box->n == UINT32_MAX) return -1;
  if (f->box->n == f->cap) {
    uint32_t nc = f->cap ? f->cap * 2u : 4u;
    JpPair *pairs;
    if (nc < f->cap) return -2;
    pairs = jp_arena_alloc(&d->arena, (size_t)nc * sizeof *pairs);
    if (!pairs) return -2;
    if (f->box->n) memcpy(pairs, f->box->u.pairs, (size_t)f->box->n * sizeof *pairs);
    f->box->u.pairs = pairs;
    f->cap = nc;
  }
  idx = f->box->n;
  f->box->u.pairs[idx].key = f->key;
  f->box->u.pairs[idx].key_n = f->key_n;
  f->box->u.pairs[idx].val = v;
  /* Record objects are small. A linear scan avoids a hash table on
     every one of them. Past 16 keys the table earns its keep, and a
     1 MiB object of distinct keys must not go quadratic. */
  if (idx < 16 && !f->hash) {
    uint32_t si;
    for (si = 0; si < idx; si++) {
      JpPair *old = &f->box->u.pairs[si];
      if (old->key_n == f->key_n &&
          (f->key_n == 0 || memcmp(old->key, f->key, f->key_n) == 0))
        return -1;
    }
  } else {
    if (!f->hash) {
      uint32_t si;
      for (si = 0; si < idx; si++) {
        hr = jp_hash_add(d, f, si);
        if (hr < 0) return hr;
      }
    }
    hr = jp_hash_add(d, f, idx);
    if (hr < 0) return hr;
  }
  f->box->n = idx + 1u;
  f->expect = JP_EXP_SEP;
  f->key = NULL;
  f->key_n = 0;
  return 0;
}

static int jp_finish(JpDoc *d, JpVal *v, JpVal **root) {
  JpFrame *f;
  if (d->sp == 0) {
    *root = v;
    return 0;
  }
  f = &d->stack[d->sp - 1];
  if (f->expect != JP_EXP_VAL) return -1;
  if (f->box->kind == JP_ARR) return jp_arr_add(d, f, v);
  return jp_obj_add(d, f, v);
}

static int jp_close(JpDoc *d, JpVal **root) {
  JpVal *box;
  if (d->sp == 0) return -1;
  box = d->stack[d->sp - 1].box;
  d->sp--;
  return jp_finish(d, box, root);
}

static void jp_skip(const uint8_t *p, size_t n, size_t *i) {
  while (*i < n) {
    unsigned char c = p[*i];
    if (c != ' ' && c != '\t' && c != '\n' && c != '\r') break;
    *i += 1;
  }
}

static int jp_parse(const uint8_t *p, size_t n, JpDoc *d, JpVal **root) {
  size_t i = 0;
  size_t steps = 0;
  size_t limit = n * 4u + 16u;
  *root = NULL;
  if (!p) p = (const uint8_t *)"";
  jp_skip(p, n, &i);
  if (i >= n) return -1;
  if (p[i] == '{' || p[i] == '[') {
    int rc = jp_push_box(d, p[i] == '[' ? JP_ARR : JP_OBJ);
    if (rc < 0) return rc;
    i++;
  } else {
    JpVal *v = NULL;
    size_t before = i;
    int rc = jp_scalar(d, p, n, &i, &v);
    if (rc < 0) return rc;
    if (i == before) return -1;
    *root = v;
  }
  while (d->sp > 0) {
    JpFrame *f;
    unsigned char c;
    int rc;
    if (++steps > limit) return -1;
    jp_skip(p, n, &i);
    if (i >= n) return -1;
    f = &d->stack[d->sp - 1];
    c = p[i];
    if (f->box->kind == JP_ARR) {
      if (f->expect == JP_EXP_VAL) {
        if (c == ']' && f->box->n == 0) {
          i++;
          rc = jp_close(d, root);
          if (rc < 0) return rc;
          continue;
        }
        if (c == '[' || c == '{') {
          i++;
          rc = jp_push_box(d, c == '[' ? JP_ARR : JP_OBJ);
          if (rc < 0) return rc;
          continue;
        }
        {
          JpVal *v = NULL;
          size_t before = i;
          rc = jp_scalar(d, p, n, &i, &v);
          if (rc < 0) return rc;
          if (i == before) return -1;
          rc = jp_finish(d, v, root);
          if (rc < 0) return rc;
          continue;
        }
      }
      if (c == ',') {
        i++;
        f->expect = JP_EXP_VAL;
        continue;
      }
      if (c == ']') {
        i++;
        rc = jp_close(d, root);
        if (rc < 0) return rc;
        continue;
      }
      return -1;
    }
    if (f->expect == JP_EXP_KEY) {
      char *key = NULL;
      uint32_t key_n = 0;
      if (c == '}' && f->box->n == 0) {
        i++;
        rc = jp_close(d, root);
        if (rc < 0) return rc;
        continue;
      }
      rc = jp_take_string(d, p, n, &i, &key, &key_n);
      if (rc < 0) return rc;
      f = &d->stack[d->sp - 1];
      f->key = key;
      f->key_n = key_n;
      f->expect = JP_EXP_COLON;
      continue;
    }
    if (f->expect == JP_EXP_COLON) {
      if (c != ':') return -1;
      i++;
      f->expect = JP_EXP_VAL;
      continue;
    }
    if (f->expect == JP_EXP_VAL) {
      if (c == '[' || c == '{') {
        i++;
        rc = jp_push_box(d, c == '[' ? JP_ARR : JP_OBJ);
        if (rc < 0) return rc;
        continue;
      }
      {
        JpVal *v = NULL;
        size_t before = i;
        rc = jp_scalar(d, p, n, &i, &v);
        if (rc < 0) return rc;
        if (i == before) return -1;
        rc = jp_finish(d, v, root);
        if (rc < 0) return rc;
        continue;
      }
    }
    if (c == ',') {
      i++;
      f->expect = JP_EXP_KEY;
      continue;
    }
    if (c == '}') {
      i++;
      rc = jp_close(d, root);
      if (rc < 0) return rc;
      continue;
    }
    return -1;
  }
  if (!*root) return -1;
  jp_skip(p, n, &i);
  if (i != n) return -1;
  if ((*root)->kind != JP_ARR && (*root)->kind != JP_OBJ) return -1;
  return 0;
}

/* Reverse [0, r) and [r, n). That is a full reverse followed by a
   right rotation of r places. With k = 1, [a, b, c, d] becomes
   [a, d, c, b]. With k = 2 it becomes [b, a, d, c]. */
static void jp_reverse(JpVal **a, uint32_t i, uint32_t j) {
  while (i < j) {
    JpVal *t;
    j--;
    if (i >= j) break;
    t = a[i];
    a[i] = a[j];
    a[j] = t;
    i++;
  }
}

static void jp_reorder_array(JpVal *a, uint32_t k) {
  uint32_t n;
  uint32_t r;
  if (!a || a->kind != JP_ARR) return;
  n = a->n;
  if (n < 2) return;
  r = k % n;
  jp_reverse(a->u.items, 0, r);
  jp_reverse(a->u.items, r, n);
}

static int jp_reorder(JpVal *root, uint32_t k) {
  JpVal **st;
  size_t sp = 0;
  size_t cap = 64;
  st = malloc(cap * sizeof *st);
  if (!st) return -2;
  st[sp++] = root;
  while (sp) {
    JpVal *v = st[--sp];
    uint32_t i;
    if (v->kind == JP_ARR) {
      jp_reorder_array(v, k);
      for (i = 0; i < v->n; i++) {
        uint8_t kd = v->u.items[i]->kind;
        if (kd != JP_ARR && kd != JP_OBJ) continue;
        if (sp == cap) {
          size_t nc = cap * 2;
          JpVal **ns;
          if (nc < cap) {
            free(st);
            return -2;
          }
          ns = realloc(st, nc * sizeof *ns);
          if (!ns) {
            free(st);
            return -2;
          }
          st = ns;
          cap = nc;
        }
        st[sp++] = v->u.items[i];
      }
    } else if (v->kind == JP_OBJ) {
      for (i = 0; i < v->n; i++) {
        uint8_t kd = v->u.pairs[i].val->kind;
        if (kd != JP_ARR && kd != JP_OBJ) continue;
        if (sp == cap) {
          size_t nc = cap * 2;
          JpVal **ns;
          if (nc < cap) {
            free(st);
            return -2;
          }
          ns = realloc(st, nc * sizeof *ns);
          if (!ns) {
            free(st);
            return -2;
          }
          st = ns;
          cap = nc;
        }
        st[sp++] = v->u.pairs[i].val;
      }
    }
  }
  free(st);
  return 0;
}

static int jp_buf_reserve(JpBuf *b, size_t need) {
  size_t nc;
  uint8_t *np;
  if (need <= b->cap) return 0;
  if (need > JP_OUT_MAX) return -1;
  nc = b->cap ? b->cap : 256;
  while (nc < need) {
    if (nc > JP_OUT_MAX / 2u) {
      nc = JP_OUT_MAX;
      break;
    }
    nc *= 2;
  }
  if (nc < need) return -1;
  np = realloc(b->p, nc);
  if (!np) return -1;
  b->p = np;
  b->cap = nc;
  return 0;
}

static int jp_putc(JpBuf *b, unsigned char c) {
  if (b->n >= b->cap) {
    size_t need = b->cap ? b->cap * 2u : 64u;
    if (b->cap && need < b->cap) return -1;
    if (jp_buf_reserve(b, need) < 0) return -1;
  }
  b->p[b->n++] = c;
  return 0;
}

static int jp_put(JpBuf *b, const void *s, size_t n) {
  if (jp_buf_reserve(b, b->n > SIZE_MAX - n ? SIZE_MAX : b->n + n) < 0) return -1;
  if (n) memcpy(b->p + b->n, s, n);
  b->n += n;
  return 0;
}

static int jp_put_str(JpBuf *b, const char *s, uint32_t n) {
  static const char hex[] = "0123456789abcdef";
  uint32_t i = 0;
  if (jp_putc(b, '"') < 0) return -1;
  while (i < n) {
    uint32_t j = i;
    unsigned char c;
    while (j < n) {
      c = s ? (unsigned char)s[j] : 0;
      if (c == '"' || c == '\\' || c < 0x20) break;
      j++;
    }
    if (j > i) {
      if (jp_put(b, s + i, (size_t)(j - i)) < 0) return -1;
      i = j;
      if (i >= n) break;
    }
    c = s ? (unsigned char)s[i] : 0;
    if (c == '"' || c == '\\') {
      if (jp_putc(b, '\\') < 0 || jp_putc(b, c) < 0) return -1;
    } else if (c < 0x20) {
      if (jp_putc(b, '\\') < 0 || jp_putc(b, 'u') < 0 || jp_putc(b, '0') < 0 || jp_putc(b, '0') < 0 ||
          jp_putc(b, (unsigned char)hex[c >> 4]) < 0 || jp_putc(b, (unsigned char)hex[c & 0x0f]) < 0)
        return -1;
    } else if (jp_putc(b, c) < 0) {
      return -1;
    }
    i++;
  }
  return jp_putc(b, '"');
}

static int jp_put_i64(JpBuf *b, int64_t v) {
  char tmp[20];
  uint32_t n = 0;
  uint64_t u;
  if (v < 0) {
    u = (uint64_t)(-(v + 1)) + 1u;
    if (jp_putc(b, '-') < 0) return -1;
  } else {
    u = (uint64_t)v;
  }
  do {
    tmp[n++] = (char)('0' + (u % 10u));
    u /= 10u;
  } while (u);
  while (n > 0) {
    if (jp_putc(b, (unsigned char)tmp[--n]) < 0) return -1;
  }
  return 0;
}

static int jp_put_real(JpBuf *b, double d) {
  char tmp[32];
  int n;
  int i;
  int marked = 0;
  if (!isfinite(d)) return -1;
  /* Shortest round trip. A whole value would come back as an integer,
     so those gain a trailing .0 and stay fractions. */
  n = d2s_buffered_n(d, tmp);
  if (n <= 0 || n >= (int)sizeof tmp) return -1;
  for (i = 0; i < n; i++) {
    if (tmp[i] == '.' || tmp[i] == 'e' || tmp[i] == 'E') marked = 1;
  }
  if (!marked) {
    if (n + 2 >= (int)sizeof tmp) return -1;
    tmp[n++] = '.';
    tmp[n++] = '0';
  }
  return jp_put(b, tmp, (size_t)n);
}

static int jp_put_scalar(JpBuf *b, const JpVal *v) {
  if (v->kind == JP_NULL) return jp_put(b, "null", 4);
  if (v->kind == JP_BOOL) return jp_put(b, v->b ? "true" : "false", v->b ? 4 : 5);
  if (v->kind == JP_INT) return jp_put_i64(b, v->u.i);
  if (v->kind == JP_REAL) return jp_put_real(b, v->u.d);
  if (v->kind == JP_STR) return jp_put_str(b, v->u.s, v->n);
  return -1;
}

static int jp_s_push(JpSFrame **st, size_t *sp, size_t *cap, JpVal *v) {
  if (*sp == *cap) {
    size_t nc = *cap ? *cap * 2 : 32;
    JpSFrame *ns;
    if (nc < *cap || nc > JP_DEPTH_MAX) return -1;
    ns = realloc(*st, nc * sizeof *ns);
    if (!ns) return -1;
    *st = ns;
    *cap = nc;
  }
  (*st)[*sp].v = v;
  (*st)[*sp].idx = 0;
  (*st)[*sp].phase = 0;
  *sp += 1;
  return 0;
}

static int jp_write(JpBuf *b, JpVal *root) {
  JpSFrame *st = NULL;
  size_t sp = 0;
  size_t cap = 0;
  if (jp_s_push(&st, &sp, &cap, root) < 0) {
    free(st);
    return -1;
  }
  while (sp) {
    JpSFrame *f = &st[sp - 1];
    JpVal *v = f->v;
    if (v->kind == JP_ARR) {
      if (f->phase == 0) {
        if (jp_putc(b, '[') < 0) goto fail;
        if (v->n == 0) {
          if (jp_putc(b, ']') < 0) goto fail;
          sp--;
          continue;
        }
        f->phase = 1;
        f->idx = 0;
      }
      if (f->idx == v->n) {
        if (jp_putc(b, ']') < 0) goto fail;
        sp--;
        continue;
      }
      if (f->idx > 0 && jp_putc(b, ',') < 0) goto fail;
      {
        JpVal *child = v->u.items[f->idx++];
        if (child->kind == JP_ARR || child->kind == JP_OBJ) {
          if (jp_s_push(&st, &sp, &cap, child) < 0) goto fail;
        } else if (jp_put_scalar(b, child) < 0) {
          goto fail;
        }
      }
      continue;
    }
    if (v->kind == JP_OBJ) {
      if (f->phase == 0) {
        if (jp_putc(b, '{') < 0) goto fail;
        if (v->n == 0) {
          if (jp_putc(b, '}') < 0) goto fail;
          sp--;
          continue;
        }
        f->phase = 1;
        f->idx = 0;
      }
      if (f->idx == v->n) {
        if (jp_putc(b, '}') < 0) goto fail;
        sp--;
        continue;
      }
      if (f->idx > 0 && jp_putc(b, ',') < 0) goto fail;
      if (jp_put_str(b, v->u.pairs[f->idx].key, v->u.pairs[f->idx].key_n) < 0) goto fail;
      if (jp_putc(b, ':') < 0) goto fail;
      {
        JpVal *child = v->u.pairs[f->idx++].val;
        if (child->kind == JP_ARR || child->kind == JP_OBJ) {
          if (jp_s_push(&st, &sp, &cap, child) < 0) goto fail;
        } else if (jp_put_scalar(b, child) < 0) {
          goto fail;
        }
      }
      continue;
    }
    if (jp_put_scalar(b, v) < 0) goto fail;
    sp--;
  }
  free(st);
  return b->n == 0 ? -1 : 0;
fail:
  free(st);
  return -1;
}

static int jp_content_ok(const MuroHttpRequest *req) {
  MuroHttpSlice ct;
  size_t i = 0;
  size_t start;
  size_t j;
  const char *lit = "application/json";
  size_t ln = 16;
  if (!muro_http_header_find(req, "content-type", &ct) || !ct.p) return 1;
  while (i < ct.n && (ct.p[i] == ' ' || ct.p[i] == '\t')) i++;
  start = i;
  while (i < ct.n && ct.p[i] != ';' && ct.p[i] != ' ' && ct.p[i] != '\t') i++;
  if (i - start != ln) return 0;
  for (j = 0; j < ln; j++) {
    unsigned char c = ct.p[start + j];
    if (c >= 'A' && c <= 'Z') c = (unsigned char)(c + 32);
    if (c != (unsigned char)lit[j]) return 0;
  }
  while (i < ct.n && (ct.p[i] == ' ' || ct.p[i] == '\t')) i++;
  if (i < ct.n && ct.p[i] != ';') return 0;
  return 1;
}

static int jp_parse_k(const uint8_t *s, size_t n, uint32_t *out) {
  uint32_t v = 0;
  size_t i;
  if (!s || n == 0 || n > 16) return -1;
  for (i = 0; i < n; i++) {
    unsigned d;
    if (s[i] < '0' || s[i] > '9') return -1;
    d = (unsigned)(s[i] - '0');
    if (v > 999999999u / 10u || (v == 999999999u / 10u && d > 999999999u % 10u)) return -1;
    v = v * 10u + d;
  }
  *out = v;
  return 0;
}

static int jp_pull(uint8_t *dst, size_t cap, void *user) {
  JpOut *o = user;
  size_t n;
  if (!o || !o->buf || cap == 0) return -1;
  if (o->off >= o->len) return 0;
  n = o->len - o->off;
  if (n > cap) n = cap;
  if (n > 1048576u) n = 1048576u;
  memcpy(dst, o->buf + o->off, n);
  o->off += n;
  return (int)n;
}

static void jp_pull_end(void *user) {
  JpOut *o = user;
  if (!o) return;
  jp_out_recycle(o->buf, o->cap);
  free(o);
}

int json_post_handle(const MuroHttpRequest *req, MuroHttpResponse *resp) {
  uint8_t kbuf[32];
  MuroHttpSlice kv;
  int dup = 0;
  int rc;
  uint32_t k = 0;
  uint8_t *body = NULL;
  const uint8_t *view = NULL;
  size_t body_n = 0;
  int owned = 0;
  JpDoc doc;
  JpVal *root = NULL;
  JpBuf buf;
  JpOut *out;
  int pr;

  memset(&doc, 0, sizeof doc);
  memset(&buf, 0, sizeof buf);
  memset(&kv, 0, sizeof kv);
  rc = muro_http_query_get(req, "k", kbuf, sizeof kbuf, &kv, &dup);
  if (rc != 1 || dup || jp_parse_k(kv.p, kv.n, &k) < 0) {
    (void)muro_http_body_discard(req);
    return jp_text(resp, 400, "Bad Request", "bad\n");
  }
  if (!jp_content_ok(req)) {
    (void)muro_http_body_discard(req);
    return jp_text(resp, 415, "Unsupported Media Type", "bad\n");
  }
  /* A fully buffered body already lives in the connection buffer for
     the rest of this call. Copying it first only adds a malloc. A
     body that has not arrived yet is taken, which may re-enter. */
  if (req->body.n > 0) {
    if (!req->body.p) return jp_text(resp, 400, "Bad Request", "bad\n");
    if (req->body.n > JP_BODY_MAX) return jp_text(resp, 413, "Payload Too Large", "bad\n");
    view = req->body.p;
    body_n = req->body.n;
  } else {
    rc = muro_http_body_take(req, &body, JP_BODY_MAX, &body_n);
    if (rc == -2) return jp_text(resp, 413, "Payload Too Large", "bad\n");
    if (rc != 1) return jp_text(resp, 400, "Bad Request", "bad\n");
    view = body ? body : (const uint8_t *)"";
    owned = 1;
  }
  pr = jp_parse(view, body_n, &doc, &root);
  if (owned) free(body);
  if (pr == -2) {
    jp_doc_free(&doc);
    return jp_text(resp, 500, "Internal Server Error", "error\n");
  }
  if (pr < 0) {
    jp_doc_free(&doc);
    return jp_text(resp, 400, "Bad Request", "bad\n");
  }
  jp_out_take(&buf);
  if (buf.cap < body_n + 64u && jp_buf_reserve(&buf, body_n + 64u) < 0) {
    jp_out_recycle(buf.p, buf.cap);
    jp_doc_free(&doc);
    return jp_text(resp, 500, "Internal Server Error", "error\n");
  }
  if (jp_reorder(root, k) < 0 || jp_write(&buf, root) < 0) {
    jp_out_recycle(buf.p, buf.cap);
    jp_doc_free(&doc);
    return jp_text(resp, 500, "Internal Server Error", "error\n");
  }
  jp_doc_free(&doc);
  out = calloc(1, sizeof *out);
  if (!out) {
    jp_out_recycle(buf.p, buf.cap);
    return jp_text(resp, 500, "Internal Server Error", "error\n");
  }
  out->buf = buf.p;
  out->len = buf.n;
  out->cap = buf.cap;
  resp->status = 200;
  resp->reason = "OK";
  resp->reason_len = 2;
  resp->headers = JP_JSON_HDR;
  resp->headers_len = sizeof JP_JSON_HDR - 1;
  resp->pull_user = out;
  resp->pull_end = jp_pull_end;
  if (out->len > JP_INLINE_MAX) {
    resp->pull = jp_pull;
    resp->has_length = 1;
    resp->content_length = out->len;
    return 0;
  }
  resp->body = out->buf;
  resp->body_len = out->len;
  return 0;
}
