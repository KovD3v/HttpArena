use std::{
    collections::HashMap,
    sync::atomic::{AtomicUsize, Ordering},
};

use akio_deflate::Format;
use akio_http::{BodyEvent, Context, message::Response};

const PARSE_MAX_BODY: usize = 4 << 20;
const PARSE_CONCURRENCY: usize = 32;
const PARSE_MAX_MULTIPART_PARTS: usize = 4096;

static PARSE_INFLIGHT: AtomicUsize = AtomicUsize::new(0);

struct ParsePermit;

impl ParsePermit {
    fn try_acquire() -> Option<Self> {
        let mut cur = PARSE_INFLIGHT.load(Ordering::Relaxed);
        loop {
            if cur >= PARSE_CONCURRENCY {
                return None;
            }
            match PARSE_INFLIGHT.compare_exchange_weak(
                cur,
                cur + 1,
                Ordering::AcqRel,
                Ordering::Relaxed,
            ) {
                Ok(_) => return Some(Self),
                Err(next) => cur = next,
            }
        }
    }
}

impl Drop for ParsePermit {
    fn drop(&mut self) {
        PARSE_INFLIGHT.fetch_sub(1, Ordering::AcqRel);
    }
}

pub fn parse(ctx: &mut Context) {
    let Some(permit) = ParsePermit::try_acquire() else {
        ctx.respond(Response::text(503, "busy").header("Connection", "close"));
        return;
    };
    if !ctx.limit_body(PARSE_MAX_BODY as u64) {
        return;
    }
    if !ctx.body_streams() {
        let body = ctx.body().to_vec();
        finish_parse(ctx, body, permit);
        return;
    }
    let mut permit = Some(permit);
    let mut buf = Vec::new();
    ctx.on_body(move |ctx, ev| match ev {
        BodyEvent::Chunk(chunk) => {
            if buf.len().saturating_add(chunk.len()) > PARSE_MAX_BODY {
                permit = None;
                buf.clear();
                ctx.respond(Response::new(413).header("Connection", "close"));
                return;
            }
            buf.extend_from_slice(chunk);
        }
        BodyEvent::TooLarge => {
            permit = None;
            buf.clear();
        }
        BodyEvent::End(_) => {
            let Some(p) = permit.take() else {
                return;
            };
            let body = std::mem::take(&mut buf);
            finish_parse(ctx, body, p);
        }
    });
}

fn finish_parse(ctx: &mut Context, body: Vec<u8>, permit: ParsePermit) {
    let enc = ctx
        .req()
        .headers
        .get("content-encoding")
        .unwrap_or("")
        .to_owned();
    let ct = ctx
        .req()
        .headers
        .get("content-type")
        .unwrap_or("")
        .to_owned();
    let _ = ctx.detach_to_pool(move |d| {
        let status = parse_payload(&enc, &ct, &body);
        drop(permit);
        d.respond(if status == 200 {
            Response::text(200, "ok")
        } else if status == 413 {
            Response::new(413).header("Connection", "close")
        } else {
            Response::new(status)
        });
    });
}

fn parse_payload(encoding: &str, content_type: &str, raw: &[u8]) -> u16 {
    let decoded;
    let body = match encoding.trim().to_ascii_lowercase().as_str() {
        "" | "identity" => raw,
        "gzip" => match akio_deflate::decompress(Format::Gzip, raw, PARSE_MAX_BODY) {
            Ok(out) => {
                decoded = out;
                &decoded
            }
            Err(akio_deflate::Error::TooLarge) => return 413,
            Err(_) => return 400,
        },
        "deflate" => match akio_deflate::decompress(Format::Zlib, raw, PARSE_MAX_BODY) {
            Ok(out) => {
                decoded = out;
                &decoded
            }
            Err(akio_deflate::Error::TooLarge) => return 413,
            Err(_) => return 400,
        },
        _ => return 415,
    };

    let (media, params) = match content_type.split_once(';') {
        Some((m, p)) => (m.trim(), p),
        None => (content_type.trim(), ""),
    };
    if media.eq_ignore_ascii_case("application/json") {
        if serde_json::from_slice::<serde_json::Value>(body).is_err() {
            return 400;
        }
    } else if media.eq_ignore_ascii_case("application/x-www-form-urlencoded") {
        let Ok(s) = std::str::from_utf8(body) else {
            return 400;
        };
        let mut map: HashMap<&str, &str> = HashMap::new();
        if !s.is_empty() {
            for pair in s.split('&') {
                let (k, v) = pair.split_once('=').unwrap_or((pair, ""));
                map.insert(k, v);
            }
        }
        std::hint::black_box(map.len());
    } else if media.eq_ignore_ascii_case("multipart/form-data") {
        let Some(boundary) = multipart_boundary(params) else {
            return 400;
        };
        return parse_multipart(body, boundary.as_bytes());
    }
    200
}

fn multipart_boundary(params: &str) -> Option<&str> {
    for part in params.split(';') {
        let Some((k, v)) = part.split_once('=') else {
            continue;
        };
        if k.trim().eq_ignore_ascii_case("boundary") {
            let v = v.trim().trim_matches('"');
            if !v.is_empty() && v.len() <= 70 {
                return Some(v);
            }
        }
    }
    None
}

fn find_bytes(haystack: &[u8], needle: &[u8]) -> Option<usize> {
    if needle.is_empty() || needle.len() > haystack.len() {
        return None;
    }
    let first = needle[0];
    let mut i = 0;
    let last = haystack.len() - needle.len();
    while i <= last {
        let rel = haystack[i..=last].iter().position(|&b| b == first)?;
        let pos = i + rel;
        if &haystack[pos..pos + needle.len()] == needle {
            return Some(pos);
        }
        i = pos + 1;
    }
    None
}

fn parse_multipart(body: &[u8], boundary: &[u8]) -> u16 {
    let mut dash = Vec::with_capacity(boundary.len() + 2);
    dash.extend_from_slice(b"--");
    dash.extend_from_slice(boundary);
    let mut next_delim = Vec::with_capacity(boundary.len() + 4);
    next_delim.extend_from_slice(b"\r\n--");
    next_delim.extend_from_slice(boundary);

    let Some(start) = find_bytes(body, &dash) else {
        return 400;
    };
    let mut pos = start + dash.len();
    let mut parts = 0usize;
    loop {
        if body[pos..].starts_with(b"--") {
            return 200;
        }
        if !body[pos..].starts_with(b"\r\n") {
            return 400;
        }
        pos += 2;
        parts += 1;
        if parts > PARSE_MAX_MULTIPART_PARTS {
            return 413;
        }
        let Some(hdr_end) = find_bytes(&body[pos..], b"\r\n\r\n") else {
            return 400;
        };
        pos += hdr_end + 4;
        let Some(rel) = find_bytes(&body[pos..], &next_delim) else {
            return 400;
        };
        pos += rel + next_delim.len();
    }
}
