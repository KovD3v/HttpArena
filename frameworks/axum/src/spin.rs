//! GET /spin/{us}: churn's costly request. Keeps the runtime worker busy for `us`
//! microseconds of the monotonic clock, where every handler runs, then answers `us`.

use std::time::{Duration, Instant};

use axum::{extract::Path, http::StatusCode};

/// The longest spin a request may ask for: one second.
const MAX_US: u64 = 1_000_000;

pub async fn spin(Path(us): Path<u64>) -> Result<String, StatusCode> {
    if us > MAX_US {
        return Err(StatusCode::BAD_REQUEST);
    }
    let end = Instant::now() + Duration::from_micros(us);
    while Instant::now() < end {}
    Ok(us.to_string())
}
