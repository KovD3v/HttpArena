#!/usr/bin/env python3
"""Validation for the json profile: POST /json?k=<k> over HTTP/1.1.

The body is {"doc": <document>, "patch": <JSON Patch>}: a JSON document whose
structure the server does not know in advance, and an RFC 6902 patch for it
made of add, remove and replace operations. The server parses the body into
its dynamic JSON type, applies the patch to the document in order, reorders
every array in it by k (reversed, then rotated right by k) and sends the
document back: json_bodies.expected. The documents and patches here are drawn
on every run, each with a structure of its own, from the generator the
benchmark's bodies come from (scripts/json_bodies.py), and a sample of the
benchmark's own bodies goes too.

Every value is compared, with its type: 1.0 is not 1, true is not 1, "1" is
not 1 and {} is not []. What the checks are after, beyond the round trip:

  - a document that cannot be changed: members and elements added, removed
    and replaced, each operation read on the document the ones before it
    left, paths written every way a JSON Pointer can be
  - answers kept from an earlier request: the same body under other k, bodies
    that differ only in their last value, many at once on other connections
  - a response copied from the request: the arrays move, and escaped letters
    must come back decoded
  - a parser that is not strict: the JSONTestSuite cases
    (scripts/json-test-suite/, github.com/nst/JSONTestSuite), each sent as the
    document of a body: every n_ case must get a 4xx, every y_ case within the
    profile's contract must round trip, and no case, i_ ones included, may take
    the server down

Usage: python3 validate-json.py [host] [port]
  Defaults: localhost 8080. VALIDATE_JSON_SEED=<n> replays a run's documents.
  Exit code 0 = all passed, 1 = failures
"""
import http.client
import importlib.util
import json
import os
import random
import re
import sys
import threading
from pathlib import Path

HOST = sys.argv[1] if len(sys.argv) > 1 else "localhost"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8080

_spec = importlib.util.spec_from_file_location("json_bodies", Path(__file__).with_name("json_bodies.py"))
bodies = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bodies)

SUITE = Path(__file__).resolve().parent / "json-test-suite" / "test_parsing"
# The largest body an entry has to take (docs: test-profiles/h1/json/implementation).
CEILING = 1024 * 1024
K_MAX = 999_999_999

# Strings a serializer has to escape, or carry through as UTF-8. The last one
# holds a backslash and "u0041" as text: it must not be decoded a second time.
HARD_STRINGS = [
    'say "hi"', "back\\slash", "a/b", "tab\there", "line\nbreak", "cr\rlf", "ctrl \x01 \x1f",
    "nul \x00 byte", "del \x7f", "separators    ", "Ünïcödé", "价格表", "🚀 rocket",
    "family 👨‍👩‍👧 and 👍🏽", 'all "of" \\ them\r\n é 🚀', "", " ", "\\u0041 stays as typed",
]
# Keys a dictionary, a case-insensitive map or an object-as-array gets wrong.
KEY_CASES = [
    "", " ", "Name", "name", "NAME", "constructor", "toString", "hasOwnProperty", "valueOf",
    "名前", "clé", "🚀", 'quo"te', "back\\slash", "tab\tkey", "line\nkey", "a.b", "a/b",
    "$id", "$ref", "$type", "@type", "-1", "1.5", "true", "null",
]
# Integers past 32 bits and up to 2^53 - 1: 16 digits, exact in a double.
INTEGERS = [0, 1, -1, 7, -42, 2**31, -(2**31) - 5, 2**32 + 1, 10**15 + 7, bodies.SAFE_INT, -bodies.SAFE_INT]
# Numbers with a fraction: they must come back as the same double.
FLOATS = [
    0.5, -0.25, 12.01, 1234.5678, 0.1, 0.30000000000000004, 1.0000000000000002,
    123456.78901234567, -98765.4321, 3.25e-07, -2.5e-05, 9007199254740.5,
]

PASS = 0
FAIL = 0


def result(label, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  PASS [{label}]{' (' + detail + ')' if detail else ''}")
    else:
        FAIL += 1
        print(f"  FAIL [{label}]{': ' + detail if detail else ''}")


def post(body: bytes, k=0, conn=None):
    """POST /json?k=<k>: (status, content type, body, whether the server closes the connection).

    Over a fresh connection, unless one is given."""
    own = conn is None
    conn = conn or http.client.HTTPConnection(HOST, PORT, timeout=30)
    try:
        conn.request("POST", f"/json?k={k}", body=body, headers={"Content-Type": "application/json"})
        response = conn.getresponse()
        return response.status, response.getheader("Content-Type") or "", response.read(), response.will_close
    finally:
        if own:
            conn.close()


def answer(status, raw, doc, ops, k, size):
    """What is wrong with the answer to `doc` patched by `ops` under k, or None."""
    if status != 200:
        return f"status {status} for a {size}-byte body: {raw[:120]!r}"
    try:
        got = bodies.parse(raw)
    except ValueError as e:
        return f"the response is not JSON ({e}): {raw[:120]!r}"
    d = bodies.differs(got, bodies.expected(doc, ops, k))
    return f"{d} (k={k}, a patch of {len(ops)} operations)" if d else None


def round_trip(doc, text=None, k=None, rng=None, conn=None, ops=(), ascii=False, body=None):
    """Send `doc` (or the JSON `text` given for it) with the patch `ops` under k
    and compare the answer. None, or what was wrong. With ascii, non-ASCII goes
    as escapes, in the patch too; `body` is sent as it is, for a body written
    another way."""
    if k is None:
        k = rng.randint(0, K_MAX)
    ops = list(ops)
    if body is None:
        body = bodies.envelope(text if text is not None else bodies.encode(doc, ascii), ops, ascii)
    status, _, raw, _ = post(body, k, conn)
    return answer(status, raw, doc, ops, k, len(body))


def drawn(rng, doc, most=40):
    """A patch for doc from the benchmark's generator, of 5 to `most` operations."""
    return bodies.patch(rng, doc, rng.randint(5, most))


def escaped(s: str) -> str:
    """s with every character written as a JSON escape: backslash, u, four hex digits."""
    return "".join("\\" + "u%04x" % ord(c) for c in s)


def shuffled(v, rng):
    """The same value with every object's keys in a random order."""
    if isinstance(v, dict):
        keys = list(v)
        rng.shuffle(keys)
        return {k: shuffled(v[k], rng) for k in keys}
    if isinstance(v, list):
        return [shuffled(x, rng) for x in v]
    return v


def alive(rng):
    """None if the server still answers a small document correctly, else what happened."""
    try:
        return round_trip({"alive": [1, 2, 3], "n": 4}, rng=rng,
                          ops=[{"op": "replace", "path": "/n", "value": 5}, {"op": "add", "path": "/alive/1", "value": 9}])
    except Exception as e:  # noqa: BLE001
        return f"{type(e).__name__}: {e}"


def in_contract(raw: bytes):
    """The document a JSONTestSuite y_ case holds, if it is one the profile
    sends (an object or array, no key twice, integers within SAFE_INT written
    as integers, other numbers with a fraction and not whole); else None."""
    ints_ok = [True]

    def as_int(s):
        v = int(s)
        if abs(v) > bodies.SAFE_INT:
            ints_ok[0] = False
        return v

    def as_float(s):
        v = float(s)
        if "." not in s or v != v or v in (float("inf"), float("-inf")) or v == int(v):
            ints_ok[0] = False
        return v

    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=bodies._object,
                         parse_constant=bodies._constant, parse_int=as_int, parse_float=as_float)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(doc, (dict, list)) or not ints_ok[0]:
        return None
    try:
        raw.decode("utf-8").encode("utf-8", "strict")
        json.dumps(doc, ensure_ascii=False).encode("utf-8", "strict")   # no lone surrogates
    except UnicodeError:
        return None
    return doc


def checked(label, fn):
    """Run one check; a connection error is that check's failure, not the script's."""
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        result(label, False, f"{type(e).__name__}: {e}")


def main():
    seed = int(os.environ.get("VALIDATE_JSON_SEED") or random.SystemRandom().randrange(1 << 32))
    rng = random.Random(seed)
    print(f"  [info] documents from seed {seed} (VALIDATE_JSON_SEED={seed} replays them)")

    def documents():
        # Ten structures drawn on the spot, every wrapper style, one record up
        # to a quarter MiB, keys in a random order, non-ASCII sent as UTF-8 in
        # half of them and as \u escapes in the other half, each with a patch
        # of 5 to 60 operations drawn as the benchmark's are.
        plans = [dict(records=1), dict(size=rng.randint(2_000, 6_000)), dict(size=rng.randint(6_000, 24_000)),
                 dict(size=rng.randint(24_000, 96_000)), dict(size=rng.randint(96_000, 256_000))]
        largest = 0
        for n in range(10):
            ascii = n % 2 == 1
            doc = bodies.document(rng, style=bodies.STYLES[n % len(bodies.STYLES)], ascii=ascii, **plans[n % len(plans)])
            doc = shuffled(doc, rng)
            text = json.dumps(doc, ensure_ascii=ascii, separators=(",", ":")).encode()
            problem = round_trip(doc, text, rng=rng, ops=drawn(rng, doc, 60), ascii=ascii)
            if problem:
                return result("json round trip", False, f"{problem}; document {n + 1} of 10, {len(text)} bytes")
            largest = max(largest, len(text))
        result("json round trip", True, f"10 structures drawn on the spot, up to {largest:,} bytes, each with a patch "
                                        "of 5 to 60 operations, every value compared")

    def benchmark():
        # The benchmark's own requests, filled the way gcannon fills them
        picks = rng.sample(range(bodies.CORPUS_SIZE), 32)
        for i in picks:
            k, doc, ops, body = bodies.split(bodies.fill(bodies.request(i), rng))
            problem = round_trip(doc, k=k, ops=ops, body=body)
            if problem:
                return result("json benchmark bodies", False, f"request {i:04d} of the corpus: {problem}")
        result("json benchmark bodies", True, f"32 of the corpus's {bodies.CORPUS_SIZE} requests, "
                                               "placeholders filled as gcannon fills them")

    def patch_ops():
        # Each operation on an object and on an array: a new member, add over
        # a member that is there, an element put in at the front, in the
        # middle, at the end by its index and by "-", removals that move the
        # elements after them down, values replaced by ones of another type.
        doc = {"obj": {"a": 1, "b": [1, 2], "c": {"d": None}},
               "arr": [10, 20, 30, 40],
               "nest": [[1, 2], {"x": [3, 4]}],
               "types": {"s": "str", "n": 5, "f": 0.5, "t": True, "z": None, "o": {}, "l": []}}
        ops = [{"op": "add", "path": "/obj/new", "value": {"k": [1, 2, 3]}},
               {"op": "add", "path": "/obj/a", "value": "over"},
               {"op": "remove", "path": "/obj/b"},
               {"op": "replace", "path": "/obj/c", "value": [None, False, {"e": []}]},
               {"op": "add", "path": "/arr/0", "value": 5},
               {"op": "add", "path": "/arr/2", "value": 15},
               {"op": "add", "path": "/arr/6", "value": 45},
               {"op": "add", "path": "/arr/-", "value": 50},
               {"op": "remove", "path": "/arr/1"},
               {"op": "replace", "path": "/arr/0", "value": {"five": 5}},
               {"op": "replace", "path": "/types/s", "value": 7},
               {"op": "replace", "path": "/types/n", "value": "7"},
               {"op": "replace", "path": "/types/f", "value": None},
               {"op": "replace", "path": "/types/t", "value": [True]},
               {"op": "replace", "path": "/types/z", "value": 0.25},
               {"op": "replace", "path": "/types/o", "value": []},
               {"op": "replace", "path": "/types/l", "value": {}},
               {"op": "add", "path": "/nest/0/1", "value": [9, 8]},
               {"op": "remove", "path": "/nest/1/x/0"},
               {"op": "add", "path": "/top", "value": [3, 2, 1]}]
        for k in (0, 1, rng.randint(2, K_MAX)):
            problem = round_trip(doc, k=k, ops=ops)
            if problem:
                return result("json patch operations", False, problem)
        result("json patch operations", True, "add, remove and replace on members and on elements: inserted at the "
                                               "front, the middle and the end (by index and by -), values of every type "
                                               "replaced by another, under three k")

    def patch_in_order():
        # Operations that only apply to what the ones before them left: into
        # an object and an array the patch made, the same index removed twice,
        # an element replaced where an insertion pushed it, a member added
        # and then removed, an array emptied and filled again.
        doc = {"list": [0, 1, 2, 3, 4, 5], "m": {"keep": 1}, "e": {"x": 1, "y": 2}}
        ops = [{"op": "add", "path": "/m/made", "value": {}},
               {"op": "add", "path": "/m/made/inner", "value": []},
               {"op": "add", "path": "/m/made/inner/-", "value": "a"},
               {"op": "add", "path": "/m/made/inner/0", "value": "b"},
               {"op": "replace", "path": "/m/made/inner/1", "value": "c"},
               {"op": "remove", "path": "/list/0"},
               {"op": "remove", "path": "/list/0"},
               {"op": "add", "path": "/list/1", "value": "x"},
               {"op": "replace", "path": "/list/2", "value": "y"},
               {"op": "add", "path": "/gone", "value": [1]},
               {"op": "remove", "path": "/gone"},
               {"op": "add", "path": "/m/keep", "value": {"again": [1, 2]}},
               {"op": "add", "path": "/m/keep/again/1", "value": 1.5},
               {"op": "remove", "path": "/e/x"},
               {"op": "remove", "path": "/e/y"},
               {"op": "remove", "path": "/list/4"},
               {"op": "remove", "path": "/list/3"},
               {"op": "remove", "path": "/list/2"},
               {"op": "remove", "path": "/list/1"},
               {"op": "remove", "path": "/list/0"},
               {"op": "add", "path": "/list/0", "value": "only"}]
        for k in (0, 1, rng.randint(2, K_MAX)):
            problem = round_trip(doc, k=k, ops=ops)
            if problem:
                return result("json patch in order", False, problem)
        result("json patch in order", True, "each operation read on what the ones before it left: into an object and "
                                             "an array the patch made, an index removed twice, an element where an "
                                             "insertion pushed it, an array emptied and filled again")

    def patch_pointers():
        # JSON Pointer as RFC 6901 writes it: "/" in a key is ~1 and "~" is
        # ~0, read in that order ("~01" is the key "~1", not "/"); the empty
        # key; "-", a plain key in an object and the end of an array; "0"
        # and "1" as an object's keys, and "0" as an array's index; non-ASCII,
        # quotes and backslashes.
        doc = {"a/b": 1, "m~n": 2, "~1": 3, "": {"": 4}, "-": [1], "0": {"1": "one"},
               "arr": [[0, 1], {"0": "zero"}], "名前": "x", " ": 5, "🔑": [], 'quo"te': 0, "back\\slash": 0}
        ops = [{"op": "replace", "path": "/a~1b", "value": 10},
               {"op": "replace", "path": "/m~0n", "value": 20},
               {"op": "replace", "path": "/~01", "value": 30},
               {"op": "replace", "path": "//", "value": 40},
               {"op": "add", "path": "/-/-", "value": 2},
               {"op": "add", "path": "/-/0", "value": 0},
               {"op": "replace", "path": "/0/1", "value": "uno"},
               {"op": "add", "path": "/0/-", "value": "dash"},
               {"op": "add", "path": "/arr/1/0", "value": "cero"},
               {"op": "add", "path": "/arr/0/0", "value": -1},
               {"op": "replace", "path": "/名前", "value": "y"},
               {"op": "remove", "path": "/ "},
               {"op": "add", "path": "/🔑/-", "value": "key"},
               {"op": "replace", "path": '/quo"te', "value": 1},
               {"op": "replace", "path": "/back\\slash", "value": 1},
               {"op": "add", "path": "/~0~1~01", "value": "new"},
               {"op": "add", "path": "/~1~1", "value": "two slashes"}]
        for ascii in (False, True):
            problem = round_trip(doc, rng=rng, ops=ops, ascii=ascii)
            if problem:
                how = "as \\u escapes" if ascii else "as UTF-8"
                return result("json patch pointers", False, f"{problem}, non-ASCII sent {how}")
        result("json patch pointers", True, "~1 and ~0 (and ~01, the key ~1), the empty key, - as a key (one there "
                                             "and one added) and as the end, 0 and 1 as keys and as an index, "
                                             "non-ASCII, quotes and backslashes")

    def patch_values():
        # Values of every kind put in by the patch, as members and as
        # elements: they must come back as exactly as the document's own, and
        # their arrays are reordered by k like the rest.
        values = INTEGERS + FLOATS + HARD_STRINGS + [True, False, None, {}, [], {"in": [1, 2, 3]},
                                                     [[1, 2], [3, [4, 5]]], {"Name": 1, "name": 2}]
        doc = {"slots": [None], "named": {}}
        ops = []
        for i, v in enumerate(values):
            ops.append({"op": "add", "path": "/slots/-", "value": v})
            ops.append({"op": "add", "path": f"/named/v{i}", "value": v})
        ops.append({"op": "replace", "path": "/slots/0", "value": {"was": None}})
        for ascii in (False, True):
            problem = round_trip(doc, rng=rng, ops=ops, ascii=ascii)
            if problem:
                how = "as \\u escapes" if ascii else "as UTF-8"
                return result("json patch values", False, f"{problem}, non-ASCII sent {how}")
        result("json patch values", True, f"{len(values)} values put in as elements and as members: integers to 2^53 - 1, "
                                           "17-digit doubles, hard strings, true, false, null, {}, [] and nested arrays")

    def arrays_by_k():
        doc = {"lengths": [list(range(n)) for n in range(10)],
               "nested": [[1, [2, 3, [4, 5, 6]], 7], [], [[[]]], [{"in": [8, 9]}, {"in": []}]],
               "objects": [{"a": [1, 2]}, {"b": [3]}, {"c": [4, 5, 6, 7]}],
               "mixed": [None, True, 1, "1", 1.5, {}, [], {"x": [None, False]}]}
        for k in (0, 1, 2, 3, 5, 7, 2520, 999_999_937, K_MAX, rng.randint(0, K_MAX)):
            problem = round_trip(doc, k=k)
            if problem:
                return result("json arrays by k", False, problem)
        result("json arrays by k", True, "arrays of 0 to 9 elements, nested and in objects, under ten k: "
                                         "0, 1, 2, 3, 5, 7, 2520, a large prime, the largest, one drawn")

    def k_every_request():
        doc = bodies.document(rng, records=6)
        ops = drawn(rng, doc, 12)
        body = bodies.envelope(bodies.encode(doc), ops)
        conn = http.client.HTTPConnection(HOST, PORT, timeout=30)
        try:
            for k in (5, 6, 5, 0, rng.randint(0, K_MAX), 1, 5):
                status, _, raw, _ = post(body, k, conn)
                problem = answer(status, raw, doc, ops, k, len(body))
                if problem:
                    return result("json k on every request", False, f"one body, k changing on one connection: {problem}")
        finally:
            conn.close()
        result("json k on every request", True, "one body seven times on one connection, k changing: "
                                                "every answer by its own k")

    def no_stale():
        # Two documents the same but for their very last value, and two patches
        # the same but for theirs, which is the body's last, sent in turns: an
        # answer kept from the last request, or keyed on part of the body, gives
        # one of them another's answer.
        doc = bodies.document(rng, records=8, style="array")
        other = json.loads(json.dumps(doc))
        other[-1]["tail"] = 2
        doc[-1]["tail"] = 1
        ops = drawn(rng, doc, 12)
        one = ops + [{"op": "add", "path": "/-", "value": 1}]
        two = ops + [{"op": "add", "path": "/-", "value": 2}]
        for d, o in ((doc, one), (other, one), (doc, two), (other, two), (doc, one)):
            problem = round_trip(d, k=3, ops=o)
            if problem:
                return result("json no stale answers", False, problem)
        result("json no stale answers", True, "documents differing only in their last value, and patches differing "
                                              "only in theirs, in turns: each answered with its own")

    def concurrent():
        docs = [bodies.document(rng, size=rng.randint(2_000, 24_000)) for _ in range(32)]
        patches = [drawn(rng, d, 20) for d in docs]
        ks = [rng.randint(0, K_MAX) for _ in docs]
        problems = [None] * len(docs)

        def one(i):
            try:
                problems[i] = round_trip(docs[i], k=ks[i], ops=patches[i])
            except Exception as e:  # noqa: BLE001
                problems[i] = f"{type(e).__name__}: {e}"
        threads = [threading.Thread(target=one, args=(i,)) for i in range(len(docs))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        bad = [(i, p) for i, p in enumerate(problems) if p]
        result("json concurrent", not bad, f"request {bad[0][0] + 1} of 32: {bad[0][1]}" if bad
               else "32 documents at once on 32 connections, each with its own patch and k, each answered with its own")

    def content_type():
        doc = bodies.document(rng, records=1)
        status, ctype, _, _ = post(bodies.envelope(bodies.encode(doc), drawn(rng, doc, 8)), rng.randint(0, K_MAX))
        result("json Content-Type", status == 200 and "application/json" in ctype.lower(),
               f"status {status}, Content-Type '{ctype}'")

    def root_array():
        doc = bodies.document(rng, records=2, style="array") + [
            7, -3, "7", None, True, False, 2.5, [], {}, [1, [2, [3, "4"]]], {"n": 5}]
        problem = round_trip(doc, rng=rng, ops=drawn(rng, doc, 10))
        result("json root array", not problem, problem or "an array at the root, every kind of value in it, patched")

    def empty():
        for doc, ops in (({}, []), ([], []),
                         ({}, [{"op": "add", "path": "/a", "value": [1, 2]}]),
                         ([], [{"op": "add", "path": "/-", "value": {}}, {"op": "add", "path": "/0", "value": [1, 2]}]),
                         ({"x": 1}, [{"op": "remove", "path": "/x"}]),
                         ([1], [{"op": "remove", "path": "/0"}])):
            problem = round_trip(doc, rng=rng, ops=ops)
            if problem:
                return result("json empty documents", False, f"{json.dumps(doc)} with {json.dumps(ops)}: {problem}")
        result("json empty documents", True, "{} and [] answered with {} and [], filled by a patch, and emptied by one")

    def any_value():
        # The same key holding every type in turn, numbers in strings, and empty
        # objects and arrays where a serializer may confuse the two or drop them.
        kinds = [1, "1", 1.5, True, False, None, {}, [], {"w": 2}, [3, "3", None, 4.25], "", 0, -12]
        doc = {
            "rows": [{"v": v, "row": i} for i, v in enumerate(kinds)],
            "strings": {"int": "42", "negative": "-7", "fraction": "3.5", "exponent": "1e5",
                        "true": "true", "null": "null", "zero": "0", "hex": "0x1F"},
            "empty": {"object": {}, "array": [], "in_array": [{}, [], [[]], [{}]], "deep": {"a": {"b": {}}}},
            "mixed": [None, True, 0, "0", 0.5, [None], {"x": None}, [[], {}]],
        }
        problem = round_trip(doc, rng=rng)
        result("json any value anywhere", not problem,
               problem or "one key holding every type in turn, numbers in strings, null, booleans, {} and []")

    def keys():
        obj = {k: rng.randint(1, 1000) for k in KEY_CASES}
        obj["k" * 1000] = rng.randint(1, 1000)
        doc = {"keys": obj,
               # only "0", "1", "2": a PHP array would turn this object into a list
               "sequential": {"0": "zero", "1": 1, "2": [2]},
               "nested": {"Name": {"name": 1}, "name": [{"NAME": 2}]}}
        for ascii in (False, True):
            text = json.dumps(doc, ensure_ascii=ascii, separators=(",", ":")).encode()
            problem = round_trip(doc, text, rng=rng)
            if problem:
                how = "as \\u escapes" if ascii else "as UTF-8"
                return result("json keys", False, f"{problem}, non-ASCII sent {how}")
        result("json keys", True, 'empty, case-only differences (Name, name, NAME), "0" "1" "2", non-ASCII, '
                                  "escapes, $ref and a 1,000-character key")

    def integers():
        # 16 digits at the top, just under 2^53: past 32 bits, past a 14-digit
        # %g, and still exact in a double.
        doc = {"values": INTEGERS, "named": {f"i{i}": v for i, v in enumerate(INTEGERS)},
               "nested": [[bodies.SAFE_INT], {"x": -bodies.SAFE_INT}]}
        problem = round_trip(doc, rng=rng)
        result("json integers", not problem,
               problem or f"0 to ±{bodies.SAFE_INT:,} (2^53 - 1), back exactly and still integers")

    def floats():
        doc = {"values": FLOATS, "named": {f"f{i}": v for i, v in enumerate(FLOATS)},
               "drawn": [bodies.number(rng, s) for s in bodies.FLOAT_STYLES for _ in range(5)]}
        # Exponents written the ways JSON allows, none of them a whole number.
        text = (json.dumps(doc, separators=(",", ":"))[:-1] + ',"exponents":[2.5E-3,-1.5e-7,7.5e-1,1.255E+2]}').encode()
        want = dict(doc, exponents=[0.0025, -1.5e-07, 0.75, 125.5])
        problem = round_trip(want, text, rng=rng)
        result("json fractions", not problem,
               problem or "17-digit doubles, small and negative ones, exponents: back as the same doubles")

    def strings():
        doc = {"values": HARD_STRINGS, "named": {f"s{i}": s for i, s in enumerate(HARD_STRINGS)},
               "long": "x" * 60_000 + "é" * 20_000 + "🚀" * 20_000}
        for ascii in (False, True):
            text = json.dumps(doc, ensure_ascii=ascii, separators=(",", ":")).encode()
            problem = round_trip(doc, text, rng=rng)
            if problem:
                how = "as \\u escapes" if ascii else "as UTF-8"
                return result("json strings", False, f"{problem}, non-ASCII sent {how}")
        result("json strings", True, "quotes, backslashes, control characters, \\u0000, U+2028, emoji sequences "
                                     "and a 100,000-character string, as UTF-8 and as \\u escapes")

    def decoded():
        # Letters written as escapes, in keys and in values, in the document
        # and in the patch: a serializer writes them back as letters; a
        # response copied from the request keeps them.
        e = escaped
        doc_text = ('{"' + e("C") + 'ity":"' + e("A") + 'rena","list":["' + e("ABC") + '",{"' + e("A") + '":"'
                    + e("C") + 'opy"}],"n":3}')
        ops_text = ('[{"op":"add","path":"/' + e("A") + 'dded","value":"' + e("B") + 'ee"},'
                    '{"op":"replace","path":"/n","value":["' + e("CA") + '"]}]')
        body = ('{"doc":' + doc_text + ',"patch":' + ops_text + '}').encode()
        want = {"City": "Arena", "list": ["ABC", {"A": "Copy"}], "n": 3}
        ops = [{"op": "add", "path": "/Added", "value": "Bee"}, {"op": "replace", "path": "/n", "value": ["CA"]}]
        k = rng.randint(0, K_MAX)
        status, _, raw, _ = post(body, k)
        problem = answer(status, raw, want, ops, k, len(body))
        if not problem and re.search(rb"\\" + b"u004[123]", raw):
            problem = "the escapes came back as they were sent: the response was copied, not serialized"
        result("json strings are decoded", not problem, problem or "letters sent as escapes, in the document and in "
                                                                   "the patch, read as letters and written as such")

    def nesting():
        def level(d):
            if d == bodies.MAX_DEPTH:
                return 7
            if d % 2 == 0:
                return {"depth": d, "f": 0.5, "next": level(d + 1)}
            return [d, 0.25, level(d + 1)]
        problem = round_trip(level(0), rng=rng)
        result("json nesting", not problem,
               problem or f"{bodies.MAX_DEPTH} levels of objects and arrays, an integer and a fraction at every one")

    def wide_and_long():
        doc = {"wide": {f"k{i:04d}": i for i in range(2000)},
               "long": [rng.randint(-1000, 1000) for _ in range(20000)]}
        ops = [{"op": "remove", "path": "/long/0"}, {"op": "add", "path": "/long/10000", "value": "middle"},
               {"op": "replace", "path": "/long/19999", "value": [1, 2]}, {"op": "remove", "path": "/wide/k0000"},
               {"op": "add", "path": "/wide/k2000", "value": 2000}, {"op": "replace", "path": "/wide/k1000", "value": {}}]
        problem = round_trip(doc, rng=rng, ops=ops)
        result("json wide and long", not problem, problem or "an object of 2,000 keys and an array of 20,000 integers, "
                                                             "both patched")

    def formatting():
        # Tabs, CRLF and spaces around every token, and the patch before the
        # document: a body's members come in any order.
        doc = shuffled(bodies.document(rng, records=5), rng)
        ops = drawn(rng, doc, 10)
        text = json.dumps({"patch": ops, "doc": doc}, ensure_ascii=False, indent="\t", separators=(" ,", " : "))
        text = ("\r\n \t" + text.replace("\n", "\r\n") + " \t\r\n").encode()
        problem = round_trip(doc, rng=rng, ops=ops, body=text)
        result("json formatting", not problem, problem or "tabs, CRLF and spaces around every token, and the patch "
                                                          "before the document")

    def keep_alive():
        conn = http.client.HTTPConnection(HOST, PORT, timeout=30)
        try:
            for n in range(3):
                doc = bodies.document(rng, size=rng.randint(2_000, 24_000))
                ops = drawn(rng, doc, 20)
                body, k = bodies.envelope(bodies.encode(doc), ops), rng.randint(0, K_MAX)
                status, _, raw, closes = post(body, k, conn)
                problem = answer(status, raw, doc, ops, k, len(body))
                if not problem and closes and n < 2:
                    problem = "the server closed the connection after answering"
                if problem:
                    return result("json keep-alive", False, f"request {n + 1} of 3 on one connection: {problem}")
        finally:
            conn.close()
        result("json keep-alive", True, "3 documents on one connection, each answered in full")

    def ceiling():
        # A body of exactly CEILING bytes: a document a little smaller, a patch
        # of up to 200 operations, and spaces before the last brace for the rest
        doc = bodies.document(rng, size=CEILING - 64 * 1024)
        ops = drawn(rng, doc, 200)
        body = bodies.envelope(bodies.encode(doc), ops)
        while len(body) > CEILING:
            ops = ops[:len(ops) // 2]
            body = bodies.envelope(bodies.encode(doc), ops)
        body = body[:-1] + b" " * (CEILING - len(body)) + b"}"
        problem = round_trip(doc, rng=rng, ops=ops, body=body)
        result("json 1 MiB body", not problem,
               problem or f"{CEILING:,} bytes, a patch of {len(ops)} operations, every value compared")

    def malformed():
        # Broken inside, and a whole body with something after it: a parser
        # that stops after the first value takes the last three.
        doc = bodies.document(rng, records=4)
        text = bodies.envelope(bodies.encode(doc), drawn(rng, doc, 8))
        for what, body in (("a body cut in half", text[: len(text) // 2]),
                           ("a ] closing a {", b'{"doc":{"a":[1,2},"patch":[]}'),
                           ("an empty body", b""),
                           ("a body with a letter after it", text + b"x"),
                           ("a body with a } after it", text + b"}"),
                           ("a body twice", text + text)):
            status = post(body, 1)[0]
            if not 400 <= status < 500:
                return result("json malformed body", False, f"{what} answered with {status}, expected 4xx")
        result("json malformed body", True, "a body cut in half, a mismatched bracket, an empty body, and a whole "
                                            "body with a letter, a } or itself after it answered with 4xx")

    def suite(prefix, label):
        # Each case is the document of a body, with an empty patch, so it is
        # read where every document is: a server can't refuse it for not
        # starting the way a body does.
        files = sorted(SUITE.glob(prefix + "*.json"))
        if not files:
            return result(label, False, f"no {prefix}*.json files in {SUITE}")
        bad, exact, other = [], 0, 0
        for n, f in enumerate(files):
            raw = f.read_bytes()
            body = b'{"doc":' + raw + b',"patch":[]}'
            try:
                status, _, out, _ = post(body, 1)
            except Exception as e:  # noqa: BLE001
                status, out = None, f"{type(e).__name__}: {e}".encode()
            if prefix == "n_":
                if status is None or not 400 <= status < 500:
                    bad.append(f"{f.name} answered with {status}, expected 4xx: {out[:60]!r}")
            elif prefix == "y_":
                doc = in_contract(raw)
                if doc is not None:
                    exact += 1
                    problem = answer(status, out, doc, [], 1, len(body)) if status is not None else out.decode()
                    if problem:
                        bad.append(f"{f.name}: {problem}")
                else:
                    other += 1
            # every case, i_ ones included: the server must still be there
            if (n + 1) % 25 == 0 or n == len(files) - 1:
                gone = alive(rng)
                if gone:
                    bad.append(f"the server stopped answering correctly at or before {f.name}: {gone}")
                    break
        if prefix == "n_":
            detail = f"all {len(files)} of the suite's invalid documents answered with 4xx"
        elif prefix == "y_":
            detail = (f"{exact} valid documents within the contract round-tripped exactly; the other "
                      f"{other} (a value at the root, a key twice, integers past 2^53) answered without harm")
        else:
            detail = f"{len(files)} implementation-defined documents, and the server still answers"
        result(label, not bad, "; ".join(bad[:3]) + (f" (+{len(bad) - 3} more)" if len(bad) > 3 else "")
               if bad else detail)

    for label, fn in [("json round trip", documents), ("json benchmark bodies", benchmark),
                      ("json patch operations", patch_ops), ("json patch in order", patch_in_order),
                      ("json patch pointers", patch_pointers), ("json patch values", patch_values),
                      ("json arrays by k", arrays_by_k), ("json k on every request", k_every_request),
                      ("json no stale answers", no_stale), ("json concurrent", concurrent),
                      ("json Content-Type", content_type), ("json root array", root_array),
                      ("json empty documents", empty), ("json any value anywhere", any_value),
                      ("json keys", keys), ("json integers", integers), ("json fractions", floats),
                      ("json strings", strings), ("json strings are decoded", decoded),
                      ("json nesting", nesting), ("json wide and long", wide_and_long),
                      ("json formatting", formatting), ("json keep-alive", keep_alive),
                      ("json 1 MiB body", ceiling), ("json malformed body", malformed)]:
        checked(label, fn)
    for prefix, label in (("n_", "json rejects what is not JSON (JSONTestSuite n_)"),
                          ("y_", "json takes what is JSON (JSONTestSuite y_)"),
                          ("i_", "json survives the implementation-defined (JSONTestSuite i_)")):
        checked(label, lambda p=prefix, l=label: suite(p, l))

    print(f"  json: {PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
