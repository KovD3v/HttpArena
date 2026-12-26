use std::{
    cell::RefCell,
    collections::HashMap,
    sync::{Arc, Mutex},
    time::{Duration, Instant},
};

use akio::{Pool, PoolConfig};
use akio_http::{Context, json, json_key, json_object, message::Response};
use askama::Template;
use postgres::{Client as PgClient, NoTls, Row, Statement, types::Json as PgJson};
use redis::Commands;
use serde::{Deserialize, Serialize};

#[derive(Clone, Copy, PartialEq, Eq, Hash)]
enum CacheKey {
    Item(i32),
    User(i32),
}

#[derive(Clone, Serialize, Deserialize)]
struct Rating {
    score: i64,
    count: i64,
}
json_object!(Rating { score, count });

#[derive(Clone, Serialize, Deserialize)]
struct DbItem {
    id: i32,
    name: String,
    category: String,
    price: i32,
    quantity: i32,
    active: bool,
    tags: Vec<String>,
    rating: Rating,
}

impl DbItem {
    fn from_row(row: &Row) -> Self {
        Self {
            id: row.get(0),
            name: row.get(1),
            category: row.get(2),
            price: row.get(3),
            quantity: row.get(4),
            active: row.get(5),
            tags: row.get::<_, PgJson<Vec<String>>>(6).0,
            rating: Rating {
                score: i64::from(row.get::<_, i32>(7)),
                count: i64::from(row.get::<_, i32>(8)),
            },
        }
    }
}

#[derive(Clone, Serialize, Deserialize)]
struct User {
    id: i32,
    name: String,
    email: String,
    plan: String,
}

#[derive(Clone, Serialize)]
#[serde(untagged)]
enum Cached {
    Item(DbItem),
    User(User),
}

#[derive(Deserialize)]
struct UpdateBody {
    name: String,
    price: i32,
    quantity: i32,
}

#[derive(Template)]
#[template(path = "fortunes.html")]
struct Fortunes<'a> {
    rows: Vec<(i32, &'a str)>,
}

struct PgSession {
    client: PgClient,
    range: Option<Statement>,
    fortunes: Option<Statement>,
    user: Option<Statement>,
    item: Option<Statement>,
    update: Option<Statement>,
}

impl PgSession {
    fn connect(url: &str) -> Result<Self, postgres::Error> {
        let client = PgClient::connect(url, NoTls)?;
        Ok(Self {
            client,
            range: None,
            fortunes: None,
            user: None,
            item: None,
            update: None,
        })
    }

    fn range_stmt(&mut self) -> Result<Statement, postgres::Error> {
        if let Some(s) = &self.range {
            return Ok(s.clone());
        }
        let s = self.client.prepare(
            "SELECT id, name, category, price, quantity, active, tags, rating_score, rating_count \
             FROM items WHERE price BETWEEN $1 AND $2 LIMIT $3",
        )?;
        self.range = Some(s.clone());
        Ok(s)
    }

    fn fortunes_stmt(&mut self) -> Result<Statement, postgres::Error> {
        if let Some(s) = &self.fortunes {
            return Ok(s.clone());
        }
        let s = self.client.prepare("SELECT id, message FROM fortune")?;
        self.fortunes = Some(s.clone());
        Ok(s)
    }

    fn user_stmt(&mut self) -> Result<Statement, postgres::Error> {
        if let Some(s) = &self.user {
            return Ok(s.clone());
        }
        let s = self
            .client
            .prepare("SELECT id, name, email, plan FROM users WHERE id=$1")?;
        self.user = Some(s.clone());
        Ok(s)
    }

    fn item_stmt(&mut self) -> Result<Statement, postgres::Error> {
        if let Some(s) = &self.item {
            return Ok(s.clone());
        }
        let s = self.client.prepare(
            "SELECT id, name, category, price, quantity, active, tags, rating_score, rating_count \
             FROM items WHERE id=$1",
        )?;
        self.item = Some(s.clone());
        Ok(s)
    }

    fn update_stmt(&mut self) -> Result<Statement, postgres::Error> {
        if let Some(s) = &self.update {
            return Ok(s.clone());
        }
        let s = self
            .client
            .prepare("UPDATE items SET name=$2, price=$3, quantity=$4 WHERE id=$1")?;
        self.update = Some(s.clone());
        Ok(s)
    }
}

#[derive(Default)]
struct WorkerState {
    pg: Option<PgSession>,
    redis: Option<redis::Connection>,
}

thread_local! {
    static WORKER: RefCell<WorkerState> = RefCell::new(WorkerState::default());
}

fn with_pg<T>(
    url: &str,
    mut f: impl FnMut(&mut PgSession) -> Result<T, postgres::Error>,
) -> Result<T, postgres::Error> {
    WORKER.with(|cell| {
        let mut st = cell.borrow_mut();
        for attempt in 0..2 {
            if st.pg.is_none() {
                st.pg = Some(PgSession::connect(url)?);
            }
            let res = f(st.pg.as_mut().expect("pg session"));
            match res {
                Ok(v) => return Ok(v),
                Err(e) => {
                    st.pg = None;
                    if attempt == 1 {
                        return Err(e);
                    }
                }
            }
        }
        unreachable!()
    })
}

fn with_redis<T>(
    url: &str,
    mut f: impl FnMut(&mut redis::Connection) -> redis::RedisResult<T>,
) -> redis::RedisResult<T> {
    WORKER.with(|cell| {
        let mut st = cell.borrow_mut();
        for attempt in 0..2 {
            if st.redis.is_none() {
                let client = redis::Client::open(url)?;
                st.redis = Some(client.get_connection()?);
            }
            let res = f(st.redis.as_mut().expect("redis conn"));
            match res {
                Ok(v) => return Ok(v),
                Err(e) => {
                    st.redis = None;
                    if attempt == 1 {
                        return Err(e);
                    }
                }
            }
        }
        unreachable!()
    })
}

pub struct Db {
    pool: Arc<Pool>,
    pg_url: String,
    redis_url: Option<String>,
    shards: Box<[Mutex<HashMap<CacheKey, (Instant, Cached)>>]>,
}

impl Db {
    pub fn from_env() -> Option<Arc<Self>> {
        let pg_url = std::env::var("DATABASE_URL").ok()?;
        if pg_url.is_empty() {
            return None;
        }
        let max_conns: usize = std::env::var("DATABASE_MAX_CONN")
            .ok()
            .and_then(|s| s.parse().ok())
            .filter(|&n| n > 0)
            .unwrap_or(256);
        let redis_url = std::env::var("REDIS_URL").ok().filter(|s| !s.is_empty());

        let mut cfg = PoolConfig::default();
        cfg.name = "akio-db".into();
        cfg.min_threads = max_conns.min(16);
        cfg.max_threads = max_conns;
        cfg.queue_capacity = 65_536;
        cfg.keep_alive = Duration::from_secs(3600);
        let pool = Pool::new(cfg);

        let shards = (0..1024)
            .map(|_| Mutex::new(HashMap::new()))
            .collect::<Vec<_>>()
            .into_boxed_slice();

        Some(Arc::new(Self {
            pool,
            pg_url,
            redis_url,
            shards,
        }))
    }

    fn shard(&self, id: i32) -> &Mutex<HashMap<CacheKey, (Instant, Cached)>> {
        &self.shards[(id as usize) % self.shards.len()]
    }

    pub fn has_redis(&self) -> bool {
        self.redis_url.is_some()
    }
}

pub fn range(ctx: &mut Context, db: &Option<Arc<Db>>) {
    let Some(db) = db.as_ref().cloned() else {
        ctx.bytes(200, "application/json", br#"{"items":[],"count":0}"#.to_vec());
        return;
    };
    let min = ctx
        .req()
        .query_param("min")
        .and_then(|s| s.trim().parse::<i32>().ok())
        .unwrap_or(10);
    let max = ctx
        .req()
        .query_param("max")
        .and_then(|s| s.trim().parse::<i32>().ok())
        .unwrap_or(50);
    let limit = ctx
        .req()
        .query_param("limit")
        .and_then(|s| s.trim().parse::<i64>().ok())
        .unwrap_or(50)
        .clamp(1, 50);

    let Some(d) = ctx.detach() else { return };
    let db_job = db.clone();
    let job = Box::new(move || {
        let rows = with_pg(&db_job.pg_url, |pg| {
            let stmt = pg.range_stmt()?;
            pg.client.query(&stmt, &[&min, &max, &limit])
        });
        match rows {
            Ok(rows) => {
                let count = rows.len();
                let mut out = Vec::with_capacity(64 + count * 256);
                json::object(&mut out, |o| {
                    o.field_with(json_key!("items"), |out| {
                        json::array(out, |a| {
                            for row in &rows {
                                let item = DbItem::from_row(row);
                                a.push_with(|out| {
                                    json::object(out, |o| {
                                        o.field(json_key!("id"), &item.id);
                                        o.field(json_key!("name"), item.name.as_str());
                                        o.field(json_key!("category"), item.category.as_str());
                                        o.field(json_key!("price"), &item.price);
                                        o.field(json_key!("quantity"), &item.quantity);
                                        o.field(json_key!("active"), &item.active);
                                        o.field(json_key!("tags"), &item.tags[..]);
                                        o.field(json_key!("rating"), &item.rating);
                                    });
                                });
                            }
                        });
                    });
                    o.field(json_key!("count"), &count);
                });
                d.respond(Response::with_body(200, "application/json", out));
            }
            Err(e) => {
                eprintln!("async-db error: {e}");
                d.respond(Response::new(500));
            }
        }
    });
    if db.pool.try_execute(job).is_err() {
        // Detached was moved into rejected job; dropping it closes cleanly or we can respond 503.
    }
}

pub fn fortunes(ctx: &mut Context, db: &Option<Arc<Db>>) {
    let Some(db) = db.as_ref().cloned() else {
        ctx.respond(Response::new(500));
        return;
    };
    let Some(d) = ctx.detach() else { return };
    let db_job = db.clone();
    let job = Box::new(move || {
        let rows = with_pg(&db_job.pg_url, |pg| {
            let stmt = pg.fortunes_stmt()?;
            pg.client.query(&stmt, &[])
        });
        match rows {
            Ok(pg_rows) => {
                let owned: Vec<(i32, String)> = pg_rows
                    .iter()
                    .map(|r| (r.get::<_, i32>(0), r.get::<_, String>(1)))
                    .collect();
                let mut rows: Vec<(i32, &str)> = owned
                    .iter()
                    .map(|(id, m)| (*id, m.as_str()))
                    .chain([(0, "Additional fortune added at request time.")])
                    .collect();
                rows.sort_unstable_by_key(|r| r.1);
                match (Fortunes { rows }).render() {
                    Ok(html) => d.respond(Response::with_body(
                        200,
                        "text/html; charset=utf-8",
                        html.into_bytes(),
                    )),
                    Err(e) => {
                        eprintln!("fortunes render error: {e}");
                        d.respond(Response::new(500));
                    }
                }
            }
            Err(e) => {
                eprintln!("fortunes db error: {e}");
                d.respond(Response::new(500));
            }
        }
    });
    let _ = db.pool.try_execute(job);
}

fn cached_response(val: &Cached, status: &'static str) -> Response {
    match serde_json::to_vec(val) {
        Ok(body) => Response::with_body(200, "application/json", body).header("X-Cache", status),
        Err(_) => Response::new(500),
    }
}

fn read_cached(db: &Db, key: CacheKey) -> Response {
    let (id, prefix, ttl_secs) = match key {
        CacheKey::User(id) => (id, "user", 30u64),
        CacheKey::Item(id) => (id, "item", 1u64),
    };
    let Some(redis_url) = db.redis_url.as_deref() else {
        return Response::new(500);
    };
    let mut guard = db
        .shard(id)
        .lock()
        .unwrap_or_else(|p| p.into_inner());
    let now = Instant::now();
    if let Some((expires, val)) = guard.get(&key) {
        if *expires > now {
            return cached_response(val, "HIT");
        }
    }
    let redis_key = format!("{prefix}:{id}");
    let raw: Option<Vec<u8>> = match with_redis(redis_url, |c| c.get(&redis_key)) {
        Ok(v) => v,
        Err(e) => {
            eprintln!("redis get error: {e}");
            return Response::new(500);
        }
    };
    let (val, cache_status) = if let Some(raw) = raw {
        let parsed = match key {
            CacheKey::User(_) => serde_json::from_slice::<User>(&raw).map(Cached::User),
            CacheKey::Item(_) => serde_json::from_slice::<DbItem>(&raw).map(Cached::Item),
        };
        match parsed {
            Ok(v) => (v, "HIT"),
            Err(_) => return Response::new(500),
        }
    } else {
        let fetched = with_pg(&db.pg_url, |pg| match key {
            CacheKey::User(uid) => {
                let stmt = pg.user_stmt()?;
                let row = pg.client.query_opt(&stmt, &[&uid])?;
                Ok(row.map(|r| {
                    Cached::User(User {
                        id: r.get(0),
                        name: r.get(1),
                        email: r.get(2),
                        plan: r.get(3),
                    })
                }))
            }
            CacheKey::Item(iid) => {
                let stmt = pg.item_stmt()?;
                let row = pg.client.query_opt(&stmt, &[&iid])?;
                Ok(row.map(|r| Cached::Item(DbItem::from_row(&r))))
            }
        });
        let val = match fetched {
            Ok(Some(v)) => v,
            Ok(None) => return Response::new(404),
            Err(e) => {
                eprintln!("pg read error: {e}");
                return Response::new(500);
            }
        };
        if let Ok(encoded) = serde_json::to_vec(&val) {
            let _ = with_redis(redis_url, |c| c.set_ex::<_, _, ()>(&redis_key, &encoded, ttl_secs));
        }
        (val, "MISS")
    };
    let resp = cached_response(&val, cache_status);
    guard.insert(key, (now + Duration::from_secs(ttl_secs), val));
    resp
}

pub fn item(ctx: &mut Context, db: &Option<Arc<Db>>) {
    let Some(db) = db.as_ref().cloned() else {
        ctx.respond(Response::new(500));
        return;
    };
    let Some(id) = ctx.param("id").and_then(|s| s.parse::<i32>().ok()) else {
        ctx.respond(Response::new(400));
        return;
    };
    let Some(d) = ctx.detach() else { return };
    let db_job = db.clone();
    let _ = db.pool.try_execute(Box::new(move || {
        d.respond(read_cached(&db_job, CacheKey::Item(id)));
    }));
}

pub fn me(ctx: &mut Context, db: &Option<Arc<Db>>) {
    let Some(db) = db.as_ref().cloned() else {
        ctx.respond(Response::new(500));
        return;
    };
    let Some(id) = ctx.header("x-user-id").and_then(|s| s.trim().parse::<i32>().ok()) else {
        ctx.respond(Response::new(401));
        return;
    };
    let Some(d) = ctx.detach() else { return };
    let db_job = db.clone();
    let _ = db.pool.try_execute(Box::new(move || {
        d.respond(read_cached(&db_job, CacheKey::User(id)));
    }));
}

pub fn update_item(ctx: &mut Context, db: &Option<Arc<Db>>) {
    let Some(db) = db.as_ref().cloned() else {
        ctx.respond(Response::new(500));
        return;
    };
    let Some(id) = ctx.param("id").and_then(|s| s.parse::<i32>().ok()) else {
        ctx.respond(Response::new(400));
        return;
    };
    let Ok(body) = serde_json::from_slice::<UpdateBody>(ctx.body()) else {
        ctx.respond(Response::new(400));
        return;
    };
    let Some(d) = ctx.detach() else { return };
    let db_job = db.clone();
    let _ = db.pool.try_execute(Box::new(move || {
        let Some(redis_url) = db_job.redis_url.as_deref() else {
            d.respond(Response::new(500));
            return;
        };
        let mut guard = db_job
            .shard(id)
            .lock()
            .unwrap_or_else(|p| p.into_inner());
        let updated = with_pg(&db_job.pg_url, |pg| {
            let stmt = pg.update_stmt()?;
            pg.client
                .execute(&stmt, &[&id, &body.name, &body.price, &body.quantity])
        });
        match updated {
            Ok(0) => d.respond(Response::new(404)),
            Ok(_) => {
                guard.remove(&CacheKey::Item(id));
                let _ = with_redis(redis_url, |c| c.del::<_, usize>(format!("item:{id}")));
                d.respond(Response::new(204));
            }
            Err(e) => {
                eprintln!("pg update error: {e}");
                d.respond(Response::new(500));
            }
        }
    }));
}
