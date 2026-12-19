//! `GET /spin/{us}`: churn's costly request. Keeps the worker busy for `us`
//! microseconds of the monotonic clock, where every handler runs, then answers `us`.

use std::time::{Duration, Instant};

use ntex::web::{self, HttpResponse};

/// The longest spin a request may ask for: one second.
const MAX_US: u64 = 1_000_000;

pub fn routes(cfg: &mut web::ServiceConfig<()>) {
    cfg.service(web::resource("/spin/{us}").route(web::get().to(spin)));
}

async fn spin(path: web::types::Path<u64>) -> HttpResponse {
    let us = path.into_inner();
    if us > MAX_US {
        return HttpResponse::BadRequest().build();
    }
    let end = Instant::now() + Duration::from_micros(us);
    while Instant::now() < end {}
    HttpResponse::Ok()
        .content_type("text/plain")
        .body(us.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    use ntex::http::header;
    use ntex::web::App;
    use ntex::web::test::{self, TestRequest};

    /// STATEMENT: `GET /spin/{us}` answers `us` in decimal as `text/plain`
    /// after at least `us` microseconds, and a 4xx to anything that is not a
    /// number from 0 to 1,000,000.
    ///
    /// HOW:
    /// - GET `/spin/0`, `/spin/0050` and `/spin/05000`; confirm `200`,
    ///   `text/plain` and `0`, `50` and `5000`.
    /// - GET `/spin/20000`; confirm `20000` and at least 20 ms gone by.
    /// - GET `/spin/abc`, `/spin/-1`, `/spin/1000001` and `/spin/1e3`; confirm
    ///   a 4xx for each.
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
            assert!(response.status().is_success(), "{uri}");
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
        assert!(response.status().is_success());
        assert_eq!(test::read_body(response).await, "20000");
        assert!(start.elapsed() >= Duration::from_millis(20));

        for uri in ["/spin/abc", "/spin/-1", "/spin/1000001", "/spin/1e3"] {
            let response = app
                .call(TestRequest::get().uri(uri).to_request())
                .await
                .unwrap();
            assert!(response.status().is_client_error(), "{uri}");
        }
    }
}
