//! GET /spin/{us}: churn's costly request. Keeps the worker busy for `us`
//! microseconds of the monotonic clock, where every handler runs, then answers `us`.

use std::time::{Duration, Instant};

use actix_web::{web, HttpResponse};

/// The longest spin a request may ask for: one second.
const MAX_US: u64 = 1_000_000;

pub async fn spin(path: web::Path<u64>) -> HttpResponse {
    let us = path.into_inner();
    if us > MAX_US {
        return HttpResponse::BadRequest().finish();
    }
    let end = Instant::now() + Duration::from_micros(us);
    while Instant::now() < end {}
    HttpResponse::Ok()
        .content_type("text/plain")
        .body(us.to_string())
}
