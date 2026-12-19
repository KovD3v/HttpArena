//! `GET /spin/{us}`: the costly request of the churn profile. The handler
//! keeps its worker busy for `us` microseconds of the monotonic clock, then
//! answers the number. It runs where every other handler runs and neither
//! sleeps nor yields: the profile measures where CPU-heavy requests land, so
//! this one has to cost the CPU it names.

use std::time::{Duration, Instant};

use ntex::web::{self, HttpResponse};

/// The longest spin a request may ask for: one second.
const MAX_US: u64 = 1_000_000;

pub fn routes(cfg: &mut web::ServiceConfig<()>) {
    cfg.service(web::resource("/spin/{us}").route(web::get().to(spin)));
}

/// `us` arrives as text and is parsed here, in decimal, so a zero-padded
/// `/spin/0050` is 50. Anything that is not a number from 0 to 1,000,000 gets
/// a 400.
async fn spin(path: web::types::Path<String>) -> HttpResponse {
    let us = match path.into_inner().parse::<u64>() {
        Ok(us) if us <= MAX_US => us,
        _ => return HttpResponse::BadRequest().build(),
    };
    let end = Instant::now() + Duration::from_micros(us);
    while Instant::now() < end {}
    HttpResponse::Ok()
        .content_type("text/plain")
        .body(us.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    use ntex::http::{StatusCode, header};
    use ntex::web::App;
    use ntex::web::test::{self, TestRequest};

    /// STATEMENT: `GET /spin/{us}` answers `us` in decimal as `text/plain`
    /// after at least `us` microseconds, and 400 to anything that is not a
    /// number from 0 to 1,000,000.
    ///
    /// HOW:
    /// - GET `/spin/0`, `/spin/0050` and `/spin/05000`; confirm `200`,
    ///   `text/plain` and `0`, `50` and `5000`.
    /// - GET `/spin/20000`; confirm `20000` and at least 20 ms gone by.
    /// - GET `/spin/abc`, `/spin/-1`, `/spin/1000001` and `/spin/1e3`; confirm
    ///   `400` for each.
    #[ntex::test]
    async fn spin_route() {
        let app = test::init_service(App::new().configure(routes)).await;

        for (uri, expected) in [
            ("/spin/0", "0"),
            ("/spin/0050", "50"),
            ("/spin/05000", "5000"),
        ] {
            let response = app
                .call(TestRequest::get().uri(uri).to_request())
                .await
                .unwrap();
            assert_eq!(response.status(), StatusCode::OK, "{uri}");
            assert_eq!(
                response.headers().get(header::CONTENT_TYPE).unwrap(),
                "text/plain"
            );
            assert_eq!(test::read_body(response).await, expected, "{uri}");
        }

        let start = Instant::now();
        let response = app
            .call(TestRequest::get().uri("/spin/20000").to_request())
            .await
            .unwrap();
        assert_eq!(response.status(), StatusCode::OK);
        assert_eq!(test::read_body(response).await, "20000");
        assert!(start.elapsed() >= Duration::from_millis(20));

        for uri in ["/spin/abc", "/spin/-1", "/spin/1000001", "/spin/1e3"] {
            let response = app
                .call(TestRequest::get().uri(uri).to_request())
                .await
                .unwrap();
            assert_eq!(response.status(), StatusCode::BAD_REQUEST, "{uri}");
        }
    }
}
