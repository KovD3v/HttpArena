//! HttpArena entry for akio (https://github.com/lesismal/akio).
//!
//! Two runtime modes controlled by `AKIO_MODE`:
//! * `epoll-workstealing` (default, `akio`): `Backend::Epoll` + `Scheduling::WorkStealing`.
//! * `uring-eventloops` (`akio-tuned`): `Backend::IoUring` + `Scheduling::EventLoops`.
//!
//! Listeners in standalone mode:
//! * 8080/tcp: HTTP/1.1 + HTTP/2 prior knowledge, WebSocket echo (`/ws`), gRPC h2c.
//! * 8082/tcp: HTTP/2 cleartext prior knowledge (h2c, dedicated engine with connection cap).
//! * 8081/tcp: HTTP/1.1 over TLS (ALPN `http/1.1`).
//! * 8443/tcp: HTTP/2 over TLS (ALPN `h2`), gRPC over TLS.
//! * 8443/udp: HTTP/3 over akio's own QUIC.
//! * 9000/tcp: opt-in TLS hardening listener (`/certs-tls`, live certificate reload via `CertStore`).
//!
//! Edge (`AKIO_EDGE=1`) and backend (`AKIO_BACKEND=1`) roles serve `gateway-64`, `gateway-h3`,
//! and `production-stack`.

use std::{
    collections::HashMap,
    net::SocketAddr,
    os::fd::AsRawFd,
    path::Path,
    sync::{
        Arc, Mutex, OnceLock,
        atomic::{AtomicUsize, Ordering},
    },
    time::Duration,
};

use akio::{
    Backend, Config, Engine, Listener, Scheduling, UringConfig, WorkStealingConfig,
    tls::{CertStore, Certificate, CertifiedKey, PrivateKey, ServerConfig, Tls},
};
use akio_http::{
    BodyEvent, BodyStream, Context, H2Config, HttpConfig, Method, Router, Service, Streaming,
    Version, WsOptions,
    client::{Client, ClientOptions},
    files::Files,
    json, json_key, json_object,
    message::Response,
    middleware::{Compress, compress},
    serve_with,
    ws::{MessageRef, WsHandler, WsSender},
};
use serde::Deserialize;
use serde_json::Value;

mod db;
mod gateway;
mod grpc;
mod parse;

#[global_allocator]
static GLOBAL: mimalloc::MiMalloc = mimalloc::MiMalloc;

const MAX_ECHO_INFLIGHT: usize = 1024;
const MAX_WS_CONNS: usize = 17_408;

static ECHO_INFLIGHT: AtomicUsize = AtomicUsize::new(0);
static WS_CONNS: AtomicUsize = AtomicUsize::new(0);

struct InflightGuard(&'static AtomicUsize);

impl InflightGuard {
    fn try_acquire(counter: &'static AtomicUsize, limit: usize) -> Option<Self> {
        let mut cur = counter.load(Ordering::Relaxed);
        loop {
            if cur >= limit {
                return None;
            }
            match counter.compare_exchange_weak(cur, cur + 1, Ordering::AcqRel, Ordering::Relaxed) {
                Ok(_) => return Some(InflightGuard(counter)),
                Err(actual) => cur = actual,
            }
        }
    }
}

impl Drop for InflightGuard {
    fn drop(&mut self) {
        self.0.fetch_sub(1, Ordering::AcqRel);
    }
}

#[derive(Deserialize, Clone)]
struct Rating {
    score: i64,
    count: i64,
}
json_object!(Rating { score, count });

#[derive(Deserialize, Clone)]
struct Item {
    id: i64,
    name: String,
    category: String,
    price: i64,
    quantity: i64,
    active: bool,
    tags: Vec<String>,
    rating: Rating,
}

static DATASET: OnceLock<Vec<Item>> = OnceLock::new();

struct LargeStatic {
    bytes: Arc<Vec<u8>>,
    mime: &'static str,
    len_str: String,
}

static LARGE_STATIC: OnceLock<HashMap<String, LargeStatic>> = OnceLock::new();

fn mime_for_ext(name: &str) -> &'static str {
    match Path::new(name).extension().and_then(|e| e.to_str()) {
        Some("js") => "application/javascript; charset=utf-8",
        Some("css") => "text/css; charset=utf-8",
        Some("html") | Some("htm") => "text/html; charset=utf-8",
        Some("json") => "application/json",
        Some("svg") => "image/svg+xml",
        Some("webp") => "image/webp",
        Some("woff2") => "font/woff2",
        _ => "application/octet-stream",
    }
}

fn load_large_static() -> HashMap<String, LargeStatic> {
    let mut map = HashMap::new();
    let Ok(entries) = std::fs::read_dir("/data/static") else {
        return map;
    };
    for ent in entries.flatten() {
        let path = ent.path();
        let Ok(meta) = ent.metadata() else { continue };
        if !meta.is_file() || meta.len() <= 64 << 10 {
            continue;
        }
        let Some(name) = ent.file_name().to_str().map(str::to_owned) else {
            continue;
        };
        if name.ends_with(".br") || name.ends_with(".gz") || name.ends_with(".zst") {
            continue;
        }
        if let Ok(bytes) = std::fs::read(&path) {
            let len_str = bytes.len().to_string();
            let mime = mime_for_ext(&name);
            map.insert(
                name,
                LargeStatic {
                    bytes: Arc::new(bytes),
                    mime,
                    len_str,
                },
            );
        }
    }
    map
}

fn load_dataset() -> Vec<Item> {
    let path = std::env::var("DATASET_PATH").unwrap_or_else(|_| "/data/dataset.json".into());
    std::fs::read(path)
        .ok()
        .and_then(|b| serde_json::from_slice(&b).ok())
        .unwrap_or_default()
}

/// Binds a TCP listener with bounded `SO_SNDBUF`, `TCP_USER_TIMEOUT`, and a bounded
/// listen backlog (inherited by accepted sockets). Bounding `SO_SNDBUF` and setting
/// `TCP_USER_TIMEOUT` prevents stalled peers from pinning kernel socket buffers or
/// `FIN-WAIT-1` orphans, while keeping `backlog` at 1024 prevents floods from filling
/// tens of thousands of pre-accepted sockets' kernel receive buffers ahead of liveness.
#[cfg(target_os = "linux")]
fn bind_bounded_tcp(
    addr: SocketAddr,
    sndbuf: i32,
    user_timeout_ms: u32,
    backlog: i32,
) -> std::io::Result<std::net::TcpListener> {
    const SOL_SOCKET: i32 = 1;
    const SO_SNDBUF: i32 = 7;
    const IPPROTO_TCP: i32 = 6;
    const TCP_USER_TIMEOUT: i32 = 18;
    unsafe extern "C" {
        fn setsockopt(
            socket: i32,
            level: i32,
            name: i32,
            value: *const std::ffi::c_void,
            option_len: u32,
        ) -> i32;
        fn listen(socket: i32, backlog: i32) -> i32;
    }
    let l = std::net::TcpListener::bind(addr)?;
    let fd = l.as_raw_fd();
    unsafe {
        let _ = setsockopt(
            fd,
            SOL_SOCKET,
            SO_SNDBUF,
            (&raw const sndbuf).cast(),
            std::mem::size_of::<i32>() as u32,
        );
        let _ = setsockopt(
            fd,
            IPPROTO_TCP,
            TCP_USER_TIMEOUT,
            (&raw const user_timeout_ms).cast(),
            std::mem::size_of::<u32>() as u32,
        );
        let _ = listen(fd, backlog);
    }
    Ok(l)
}

fn query_i64(ctx: &Context, name: &str) -> Option<i64> {
    ctx.req().query_param(name)?.trim().parse().ok()
}

/// Rejects malformed `Host` headers (userinfo, path, or comma-separated multiple hosts) per RFC 9110 §7.2.
fn baseline(ctx: &mut Context) {
    let mut sum = query_i64(ctx, "a").unwrap_or(0) + query_i64(ctx, "b").unwrap_or(0);
    if !ctx.body().is_empty() {
        if let Some(n) = std::str::from_utf8(ctx.body())
            .ok()
            .and_then(|s| s.trim().parse::<i64>().ok())
        {
            sum += n;
        }
    }
    let mut buf = itoa::Buffer::new();
    ctx.text(200, buf.format(sum));
}

fn pipeline(ctx: &mut Context) {
    ctx.text(200, "ok");
}

fn json_items(ctx: &mut Context) {
    let Some(count) = ctx.param("count").and_then(|c| c.parse::<usize>().ok()) else {
        ctx.respond(Response::new(400));
        return;
    };
    let m = query_i64(ctx, "m").unwrap_or(1);
    let data = DATASET.get().map(Vec::as_slice).unwrap_or(&[]);
    let count = count.min(data.len());
    let mut out = Vec::with_capacity(64 + count * 256);
    json::object(&mut out, |o| {
        o.field_with(json_key!("items"), |out| {
            json::array(out, |a| {
                for d in &data[..count] {
                    a.push_with(|out| {
                        json::object(out, |o| {
                            o.field(json_key!("id"), &d.id);
                            o.field(json_key!("name"), d.name.as_str());
                            o.field(json_key!("category"), d.category.as_str());
                            o.field(json_key!("price"), &d.price);
                            o.field(json_key!("quantity"), &d.quantity);
                            o.field(json_key!("active"), &d.active);
                            o.field(json_key!("tags"), &d.tags[..]);
                            o.field(json_key!("rating"), &d.rating);
                            o.field(json_key!("total"), &(d.price * d.quantity * m));
                        });
                    });
                }
            });
        });
        o.field(json_key!("count"), &count);
    });
    ctx.bytes(200, "application/json", out);
}

fn reorder_json(value: &mut Value, k: usize) {
    match value {
        Value::Array(values) => {
            let n = values.len();
            if n > 1 {
                values.reverse();
                values.rotate_right(k % n);
            }
            for v in values {
                reorder_json(v, k);
            }
        }
        Value::Object(map) => {
            for v in map.values_mut() {
                reorder_json(v, k);
            }
        }
        _ => {}
    }
}

fn json_round_trip(ctx: &mut Context) {
    let Some(k) = ctx
        .req()
        .query_param("k")
        .and_then(|s| s.trim().parse::<usize>().ok())
    else {
        ctx.respond(Response::new(400));
        return;
    };
    let Ok(mut doc) = serde_json::from_slice::<Value>(ctx.body()) else {
        ctx.respond(Response::new(400));
        return;
    };
    if !matches!(doc, Value::Object(_) | Value::Array(_)) {
        ctx.respond(Response::new(400));
        return;
    }
    reorder_json(&mut doc, k);
    match serde_json::to_vec(&doc) {
        Ok(out) => ctx.bytes(200, "application/json", out),
        Err(_) => ctx.respond(Response::new(500)),
    }
}

fn echo_buffered(ctx: &mut Context) {
    let body = ctx.body().to_vec();
    ctx.bytes(200, "application/octet-stream", body);
}

/// Streams the request body straight back with backpressure, a 128 KiB cap, and
/// a concurrency bulkhead so chunk/upload floods shed excess connections cleanly
/// without starving liveness probes.
fn echo_stream(ctx: &mut Context) {
    if !ctx.body_streams() {
        let body = ctx.body().to_vec();
        ctx.bytes(200, "application/octet-stream", body);
        return;
    }
    if !ctx.limit_body(128 << 10) {
        return;
    }
    let Some(guard) = InflightGuard::try_acquire(&ECHO_INFLIGHT, MAX_ECHO_INFLIGHT) else {
        ctx.respond(Response::text(503, "Service Unavailable").header("Connection", "close"));
        return;
    };
    let mut head = Response::new(200).header("Content-Type", "application/octet-stream");
    if let Some(cl) = ctx.req().headers.get("content-length") {
        let cl = cl.trim();
        if !cl.is_empty() && cl.bytes().all(|b| b.is_ascii_digit()) {
            head = head.header("Content-Length", cl);
        }
    }
    let reads = ctx.body_reads();
    let Some(stream) = ctx.stream_head(head) else {
        return;
    };
    let mut stream = Some(stream);
    let mut guard = Some(guard);
    ctx.on_body(move |_ctx, ev| match ev {
        BodyEvent::Chunk(data) => {
            if let Some(s) = stream.as_ref() {
                if s.write(data).is_err() {
                    stream = None;
                    guard = None;
                    return;
                }
                if s.queued_bytes() >= 4 << 10 {
                    if let Some(r) = reads.as_ref() {
                        r.hold(true);
                        let r = r.clone();
                        s.on_drain(move || r.hold(false));
                    }
                }
            }
        }
        BodyEvent::End(_) => {
            if let Some(s) = stream.take() {
                s.finish();
            }
            guard = None;
        }
        BodyEvent::TooLarge => {
            stream = None;
            guard = None;
        }
    });
}

/// Streams a large plaintext static file in 4 KiB chunks paced by `on_drain`.
/// Writing 4 KiB per syscall with bounded `SO_SNDBUF` keeps per-socket kernel
/// `Send-Q` small instead of a 64 KiB loopback `sendfile` segment, and leaves
/// unsent chunks in akio's queue so `write_timeout` reaps slow readers.
fn pump_static(slot: Arc<Mutex<Option<BodyStream>>>, data: Arc<Vec<u8>>, mut off: usize) {
    const CHUNK: usize = 4096;
    let Some(stream) = slot.lock().unwrap_or_else(|e| e.into_inner()).take() else {
        return;
    };
    while off < data.len() {
        let end = (off + CHUNK).min(data.len());
        if stream.write(&data[off..end]).is_err() {
            return;
        }
        off = end;
        if stream.queued_bytes() > 0 && off < data.len() {
            let next_slot = slot.clone();
            let d = data;
            stream.on_drain(move || pump_static(next_slot, d, off));
            *slot.lock().unwrap_or_else(|e| e.into_inner()) = Some(stream);
            return;
        }
    }
    stream.finish();
}

struct PlainStatic {
    files: Files,
}

impl Service for PlainStatic {
    fn call(&self, ctx: &mut Context) {
        let req = ctx.req();
        if req.method == Method::Get
            && matches!(req.version, Version::Http11 | Version::Http10)
            && req.headers.get("accept-encoding").is_none()
            && req.headers.get("range").is_none()
            && req.headers.get("if-none-match").is_none()
            && req.headers.get("if-modified-since").is_none()
            && req.headers.get("if-match").is_none()
            && req.headers.get("if-unmodified-since").is_none()
            && req.headers.get("if-range").is_none()
        {
            if let Some(path) = ctx.param("path") {
                let name = path.trim_start_matches('/');
                if let Some(entry) = LARGE_STATIC.get().and_then(|m| m.get(name)) {
                    let head = Response::new(200)
                        .header("Content-Type", entry.mime)
                        .header("Content-Length", entry.len_str.as_str())
                        .header("Accept-Ranges", "bytes");
                    if let Some(stream) = ctx.stream_head(head) {
                        let data = entry.bytes.clone();
                        let first = data.len().min(4096);
                        if stream.write(&data[..first]).is_ok() {
                            if first < data.len() {
                                let slot = Arc::new(Mutex::new(None));
                                let next_slot = slot.clone();
                                stream.on_drain(move || pump_static(next_slot, data, first));
                                *slot.lock().unwrap_or_else(|e| e.into_inner()) = Some(stream);
                            } else {
                                stream.finish();
                            }
                        }
                    }
                    return;
                }
            }
        }
        self.files.call(ctx);
    }
}

fn delay(ctx: &mut Context) {
    let Some(ms) = ctx.param("ms").and_then(|m| m.parse::<u64>().ok()) else {
        ctx.respond(Response::new(400));
        return;
    };
    let mut buf = itoa::Buffer::new();
    let body = buf.format(ms).to_owned();
    if ms == 0 {
        ctx.text(200, body);
        return;
    }
    ctx.after(Duration::from_millis(ms), move |d| {
        d.respond(Response::text(200, body));
    });
}

fn spec_get(ctx: &mut Context) {
    ctx.text(200, "spec ok");
}

fn spec_options(ctx: &mut Context) {
    ctx.respond(Response::new(200).header("Allow", "GET, HEAD, POST, OPTIONS"));
}

fn spec_headers(ctx: &mut Context) {
    let mut out = String::new();
    for (k, v) in ctx.req().headers.iter() {
        out.push_str(k);
        out.push_str(": ");
        out.push_str(v);
        out.push('\n');
    }
    ctx.text(200, out);
}

struct EchoWs {
    _guard: InflightGuard,
}

impl WsHandler for EchoWs {
    fn on_open(&mut self, ws: &WsSender) {
        let _ = ws.set_max_queued_bytes(Some(256 << 10));
    }

    fn on_message_ref(&mut self, ws: &WsSender, msg: MessageRef<'_>) {
        let res = match msg {
            MessageRef::Text(t) => ws.send_text(t),
            MessageRef::Binary(b) => ws.send_binary(b),
        };
        if res.is_err() {
            ws.abort();
        }
    }
}

fn build_app_router(db: Option<Arc<db::Db>>, tuned: bool, cache_large_files: bool) -> Router {
    let ws = WsOptions::default();
    let mut comp = Compress::default();
    comp.min_bytes = 200;
    if tuned {
        comp.level = 1;
    }

    let db_range = db.clone();
    let db_fortunes = db.clone();
    let has_redis = db.as_ref().is_some_and(|d| d.has_redis());

    let mut r = Router::new()
        .get("/json/:count", json_items)
        .get("/public/json/:count", json_items)
        .get("/async-db", move |ctx: &mut Context| {
            db::range(ctx, &db_range);
        })
        .layer(compress(comp))
        .get("/baseline11", baseline)
        .post("/baseline11", baseline)
        .get("/baseline2", baseline)
        .get("/public/baseline", baseline)
        .get("/pipeline", pipeline)
        .post("/json", json_round_trip)
        .post("/echo", Streaming(echo_stream))
        .post("/parse", Streaming(parse::parse))
        .get("/delay/:ms", delay)
        .get("/fortunes", move |ctx: &mut Context| {
            db::fortunes(ctx, &db_fortunes);
        })
        .get("/ws", move |ctx: &mut Context| {
            let Some(guard) = InflightGuard::try_acquire(&WS_CONNS, MAX_WS_CONNS) else {
                ctx.respond(
                    Response::text(503, "Service Unavailable").header("Connection", "close"),
                );
                return;
            };
            ctx.upgrade_websocket(EchoWs { _guard: guard }, &ws);
        })
        .get("/spec", spec_get)
        .post("/spec", echo_buffered)
        .options("/spec", spec_options)
        .get("/spec/headers", spec_headers)
        .post("/spec/headers", spec_headers)
        .post("/benchmark.BenchmarkService/GetSum", grpc::server());

    r = if cache_large_files {
        r.get(
            "/static/*path",
            Files::new("/data/static").max_cached_bytes(1 << 20).watch(true),
        )
    } else {
        r.get(
            "/static/*path",
            PlainStatic {
                files: Files::new("/data/static").watch(true),
            },
        )
    };

    if has_redis {
        let db_item = db.clone();
        let db_upd = db.clone();
        let db_me = db;
        r = r
            .get("/api/items/:id", move |ctx: &mut Context| {
                db::item(ctx, &db_item);
            })
            .post("/api/items/:id", move |ctx: &mut Context| {
                db::update_item(ctx, &db_upd);
            })
            .get("/api/me", move |ctx: &mut Context| {
                db::me(ctx, &db_me);
            });
    }
    r
}

fn build_edge_router(client_cell: Arc<OnceLock<Client>>) -> Router {
    Router::new()
        .get(
            "/static/*path",
            Files::new("/data/static").max_cached_bytes(1 << 20).watch(true),
        )
        .fallback(move |ctx: &mut Context| {
            gateway::proxy(ctx, &client_cell);
        })
}

fn load_tls_pair(cert_path: &str, key_path: &str) -> Option<(Vec<Certificate>, PrivateKey)> {
    let cert = std::fs::read(cert_path).ok()?;
    let key = std::fs::read(key_path).ok()?;
    Some((
        Certificate::from_pem(&cert).ok()?,
        PrivateKey::from_pem(&key).ok()?,
    ))
}

fn start_tls_check_reloader(cert_path: &str, key_path: &str) -> Option<CertStore> {
    let cert = std::fs::read(cert_path).ok()?;
    let key = std::fs::read(key_path).ok()?;
    let ck = CertifiedKey::from_pem(&cert, &key).ok()?;
    let store = CertStore::new();
    store.set_default(Some(ck));

    let store_bg = store.clone();
    let cert_p = cert_path.to_owned();
    let key_p = key_path.to_owned();
    std::thread::spawn(move || {
        let mut last_cert = cert;
        let mut last_key = key;
        loop {
            std::thread::sleep(Duration::from_millis(200));
            let Ok(c) = std::fs::read(&cert_p) else {
                continue;
            };
            let Ok(k) = std::fs::read(&key_p) else {
                continue;
            };
            if c == last_cert && k == last_key {
                continue;
            }
            if let Ok(ck) = CertifiedKey::from_pem(&c, &k) {
                store_bg.set_default(Some(ck));
                last_cert = c;
                last_key = k;
            }
        }
    });

    Some(store)
}

fn effective_cpus() -> usize {
    let host = std::thread::available_parallelism().map_or(1, |n| n.get());
    #[cfg(target_os = "linux")]
    {
        if let Ok(s) = std::fs::read_to_string("/sys/fs/cgroup/cpu.max") {
            let mut parts = s.split_whitespace();
            if let (Some(q), Some(p)) = (parts.next(), parts.next()) {
                if let (Ok(quota), Ok(period)) = (q.parse::<u64>(), p.parse::<u64>()) {
                    if period > 0 {
                        let cpus = quota.div_ceil(period).max(1) as usize;
                        return cpus.min(host);
                    }
                }
            }
        }
        if let (Ok(qs), Ok(ps)) = (
            std::fs::read_to_string("/sys/fs/cgroup/cpu/cpu.cfs_quota_us"),
            std::fs::read_to_string("/sys/fs/cgroup/cpu/cpu.cfs_period_us"),
        ) {
            if let (Ok(quota), Ok(period)) = (qs.trim().parse::<i64>(), ps.trim().parse::<i64>()) {
                if quota > 0 && period > 0 {
                    let cpus = ((quota + period - 1) / period).max(1) as usize;
                    return cpus.min(host);
                }
            }
        }
    }
    host
}

fn main() -> std::io::Result<()> {
    let _ = DATASET.set(load_dataset());
    let _ = LARGE_STATIC.set(load_large_static());

    let mode = std::env::var("AKIO_MODE").unwrap_or_else(|_| "epoll-workstealing".into());
    let tuned = mode == "uring-eventloops";
    let is_edge = std::env::var("AKIO_EDGE").as_deref() == Ok("1");
    let is_backend = std::env::var("AKIO_BACKEND").as_deref() == Ok("1");

    let threads = std::env::var("AKIO_THREADS")
        .ok()
        .and_then(|t| t.parse().ok())
        .unwrap_or_else(effective_cpus);

    let configure_tcp = |l: Listener| -> Listener {
        if tuned {
            l.backend(Backend::IoUring(UringConfig::default()))
                .scheduling(Scheduling::EventLoops)
        } else {
            l.backend(Backend::Epoll)
                .scheduling(Scheduling::WorkStealing(WorkStealingConfig::default()))
        }
    };

    // Keep default backlog (1024) so floods cannot pre-accept 32k sockets' kernel
    // receive buffers ahead of liveness probes.
    let mut engine_cfg = Config::default();
    engine_cfg.read_buffer = 16 << 10;
    engine_cfg.write_high_watermark = 32 << 10;
    engine_cfg.max_queued_bytes = 4 << 20;
    engine_cfg.write_timeout = Some(Duration::from_secs(1));

    let mut h2_cfg = H2Config::default();
    h2_cfg.max_body_bytes = 2 << 20;
    h2_cfg.max_pending_bytes = 1 << 20;
    h2_cfg.max_conn_pending_bytes = 4 << 20;

    let mut cfg = HttpConfig::default();
    cfg.max_body_bytes = 2 << 20;
    cfg.head_timeout = Some(Duration::from_secs(5));
    cfg.body_timeout = Some(Duration::from_secs(5));
    cfg.encode_into_send_queue = true;
    cfg.h2 = Some(h2_cfg);

    let mut cfg_h1 = cfg.clone();
    cfg_h1.h2 = None;

    let mut cfg_h2_only = cfg.clone();
    cfg_h2_only.http1 = false;

    let any = |port: u16| SocketAddr::from(([0, 0, 0, 0], port));

    if is_edge {
        let client_cell: Arc<OnceLock<Client>> = Arc::new(OnceLock::new());
        let mut b = Engine::builder()
            .io_threads(threads)
            .client_threads(threads);
        if let Some((certs, key)) = load_tls_pair("/certs/server.crt", "/certs/server.key") {
            let h2 = ServerConfig::builder(certs.clone(), key.clone())
                .alpn(["h2", "http/1.1"])
                .build()?;
            b = b.listen(configure_tcp(Listener::tcp(any(8443))).serve(Tls::server(
                h2,
                serve_with(cfg.clone(), build_edge_router(client_cell.clone())),
            )));
            let quic = akio_h3::server_config(certs, key)
                .map_err(|e| std::io::Error::other(e.to_string()))?;
            b = b.listen(
                Listener::udp(any(8443))
                    .threads(threads)
                    .serve(akio_h3::serve(quic, build_edge_router(client_cell.clone()))),
            );
        }
        let engine = Arc::new(b.build()?);
        let mut opts = ClientOptions::default();
        opts.max_idle_per_host = 512;
        opts.max_idle = 1024;
        let client = Client::new(engine.clone()).with_options(opts);
        let _ = client_cell.set(client);
        return engine.run();
    }

    let db = db::Db::from_env();

    if is_backend {
        let engine = Engine::builder()
            .config(engine_cfg)
            .io_threads(threads)
            .listen(
                configure_tcp(Listener::tcp(any(8080)))
                    .serve(serve_with(cfg, build_app_router(db, tuned, false))),
            )
            .build()?;
        return engine.run();
    }

    let mut b = Engine::builder().config(engine_cfg.clone()).io_threads(threads);

    // Standalone mode: plaintext HTTP/1 + WS + gRPC h2c on :8080.
    // Cap SO_SNDBUF (4 KiB -> kernel 8 KiB) and TCP_USER_TIMEOUT (2s) with backlog=1024
    // so slow-read and ws-pong-flood peers cannot pin kernel buffers or FIN-WAIT-1 orphans.
    #[cfg(target_os = "linux")]
    let plain_listener =
        Listener::tcp_from_std(bind_bounded_tcp(any(8080), 4096, 2000, 1024)?);
    #[cfg(not(target_os = "linux"))]
    let plain_listener = Listener::tcp(any(8080));
    b = b.listen(
        configure_tcp(plain_listener)
            .serve(serve_with(cfg.clone(), build_app_router(db.clone(), tuned, false))),
    );

    // Dedicated h2c prior-knowledge engine on :8082 with bounded SO_SNDBUF,
    // TCP_USER_TIMEOUT, connection cap, and tight per-connection / global send budgets
    // so H2 PING floods cannot exhaust kernel or userspace memory on high-core hosts.
    let mut h2c_engine_cfg = engine_cfg;
    h2c_engine_cfg.max_accepted_connections = 4096;
    h2c_engine_cfg.max_pending_bytes = Some(64 << 20);
    h2c_engine_cfg.write_high_watermark = 16 << 10;
    h2c_engine_cfg.max_queued_bytes = 256 << 10;
    h2c_engine_cfg.write_timeout = Some(Duration::from_secs(1));
    #[cfg(target_os = "linux")]
    let h2c_listener =
        Listener::tcp_from_std(bind_bounded_tcp(any(8082), 16 << 10, 2000, 1024)?);
    #[cfg(not(target_os = "linux"))]
    let h2c_listener = Listener::tcp(any(8082));
    let h2c_engine = Engine::builder()
        .config(h2c_engine_cfg)
        .io_threads(threads)
        .listen(
            configure_tcp(h2c_listener)
                .serve(serve_with(cfg_h2_only.clone(), build_app_router(db.clone(), tuned, true))),
        )
        .build()?;
    std::thread::spawn(move || {
        let _ = h2c_engine.run();
    });

    if let Some((certs, key)) = load_tls_pair("/certs/server.crt", "/certs/server.key") {
        let h1 = ServerConfig::builder(certs.clone(), key.clone())
            .alpn(["http/1.1"])
            .build()?;
        b = b.listen(
            configure_tcp(Listener::tcp(any(8081))).serve(Tls::server(
                h1,
                serve_with(cfg_h1.clone(), build_app_router(db.clone(), tuned, true)),
            )),
        );

        let h2 = ServerConfig::builder(certs.clone(), key.clone())
            .alpn(["h2"])
            .build()?;
        b = b.listen(
            configure_tcp(Listener::tcp(any(8443))).serve(Tls::server(
                h2,
                serve_with(cfg_h2_only, build_app_router(db.clone(), tuned, true)),
            )),
        );

        // Dedicated UDP engine for HTTP/3 so read_buffer stays 64 KiB (required for UDP GRO).
        let quic = akio_h3::server_config(certs, key)
            .map_err(|e| std::io::Error::other(e.to_string()))?;
        let h3_engine = Engine::builder()
            .io_threads(threads)
            .listen(
                Listener::udp(any(8443))
                    .threads(threads)
                    .serve(akio_h3::serve(quic, build_app_router(db.clone(), tuned, true))),
            )
            .build()?;
        std::thread::spawn(move || {
            let _ = h3_engine.run();
        });
    }

    // Opt-in TLS hardening listener on port 9000 (/certs-tls with live rotation).
    if let Some(store) = start_tls_check_reloader("/certs-tls/server.crt", "/certs-tls/server.key")
    {
        let tls_check_cfg = ServerConfig::builder_with_resolver(Arc::new(store))
            .alpn(["http/1.1"])
            .build()?;
        b = b.listen(
            configure_tcp(Listener::tcp(any(9000))).serve(Tls::server(
                tls_check_cfg,
                serve_with(cfg_h1, build_app_router(db, tuned, true)),
            )),
        );
    }

    let engine = b.build()?;
    engine.run()
}
