---
title: Validation
seo_title: "Connection Churn Benchmark: Validation Checks"
description: "The checks validate.sh runs for the churn benchmark: the baseline suite, a listener on every loopback address, and the /spin endpoint."
---

Most sessions send the baseline GET to `/baseline11`, so `validate.sh` runs the [baseline checks](/docs/test-profiles/h1/baseline/validation/) for every framework subscribed to `churn`. These are its own.

## A listener on every address

The sessions are spread over `127.0.0.1` to `127.0.0.32`, as for [CON-1M](/docs/test-profiles/h1/connections/validation/#a-listener-on-every-address). Validation sends the baseline request to both ends of that range:

| check | request | expected |
|---|---|---|
| GET /baseline11 on 127.0.0.2 | `GET http://127.0.0.2:8080/baseline11?a=13&b=42` | `55` |
| GET /baseline11 on 127.0.0.32 | `GET http://127.0.0.32:8080/baseline11?a=13&b=42` | `55` |

To pass, listen on `0.0.0.0` or `[::]`.

## Zero

Sends `GET /spin/0` and verifies the body is `0`.

## Leading zeros

Sends `GET /spin/0050` and verifies the body is `50`: the number is read in decimal, leading zeros and all. The load generator pads the number it draws to the digits of its range's top, so `/spin/050` and `/spin/05000` reach the server.

## Content-Type header

Verifies the `Content-Type` response header of `GET /spin/1000` is `text/plain`.

## Randomized spin

Sends `GET /spin/{us}` with `{us}` drawn fresh between 20,000 and 60,000. Verifies:

- the response is `200`
- the body is the requested number
- the response did not arrive before `us` microseconds had passed

## The spin uses the CPU

Sends `GET /spin/40000` 25 times, one after another: a second of spinning. The server's CPU, read from its container's cgroup, has to grow by at least 800 ms over them.

A server that sleeps for the time asked, or answers from a cache, passes every check above and fails this one. Where the cgroup can't be read (cgroup v1, rootless Docker), `validate.sh` skips it and says so.
