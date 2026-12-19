//! GET /spin/{us}: the costly request of the churn profile. The handler keeps
//! its worker busy for `us` microseconds of the monotonic clock, then answers
//! the number. It runs where every other handler runs and neither sleeps nor
//! yields: the profile measures where CPU-heavy requests land, so this one has
//! to cost the CPU it names.

use std::time::{Duration, Instant};

use actix_web::{web, HttpResponse};

/// The longest spin a request may ask for: one second.
const MAX_US: u64 = 1_000_000;

/// `us` arrives as text and is parsed here, in decimal, so a zero-padded
/// `/spin/0050` is 50. A `web::Path<u64>` that fails to parse answers 404,
/// and a value that is not a number from 0 to 1,000,000 has to get a 400.
pub async fn spin(path: web::Path<String>) -> HttpResponse {
    let us = match path.parse::<u64>() {
        Ok(us) if us <= MAX_US => us,
        _ => return HttpResponse::BadRequest().finish(),
    };
    let end = Instant::now() + Duration::from_micros(us);
    while Instant::now() < end {}
    HttpResponse::Ok()
        .content_type("text/plain")
        .body(us.to_string())
}
