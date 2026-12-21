---
title: Validation
seo_title: "Connection Churn Benchmark: Validation Checks"
description: "The checks validate.sh runs for the churn benchmark: the baseline suite, a listener on every loopback address, the /spin endpoint, and connections kept open."
---

Most sessions send the baseline GET to `/baseline11`, so `validate.sh` runs the [baseline checks](/docs/test-profiles/h1/baseline/validation/) for every framework subscribed to `churn`. These are its own.

## A listener on every address

The sessions are spread over `127.0.0.1` to `127.0.0.32`, so validation sends the baseline request to both ends of that range, [as for CON-1M](/docs/test-profiles/h1/connections/validation/#a-listener-on-every-address). To pass, listen on `0.0.0.0` or `[::]`.

## Zero

Sends `GET /spin/0` and verifies the body is `0`.

## Leading zeros

Sends `GET /spin/0050` and verifies the body is `50`: the number is read in decimal, leading zeros and all. The load generator pads the number it draws to the digits of its range's top, so `/spin/050` and `/spin/05000` reach the server.

## Content-Type header

Verifies the `Content-Type` response header of `GET /spin/1000` is `text/plain`.

## Past a second

Sends `GET /spin/1000001` and verifies the answer is a `4xx`, any of them: `us` is 0 to 1,000,000.

## Randomized spin

Sends `GET /spin/{us}` with `{us}` drawn fresh between 20,000 and 60,000. Verifies:

- the response is `200`
- the body is the requested number
- the response did not arrive before `us` microseconds had passed

## The spin uses the CPU

Sends `GET /spin/40000` 25 times, one after another: a second of spinning. The server's CPU, read from its container's cgroup, has to grow by at least 800 ms over them.

A server that sleeps for the time asked, or answers from a cache, passes every check above and fails this one. Where the cgroup can't be read (cgroup v1, rootless Docker), `validate.sh` skips it and says so.

## Connections kept open

Sends 200 baseline requests one after another on one connection, as many as the longest session sends, then nothing. Verifies:

- every request is answered `200` on that connection, without `Connection: close`
- the server neither closes the connection nor sends anything for 30 s after the last request

An idle timeout under 30 s, a keep-alive limit of 200 requests or fewer, or a `Connection: close` fails it. The check takes 30 s.
