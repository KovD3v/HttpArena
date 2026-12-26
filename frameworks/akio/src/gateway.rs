use std::sync::{Arc, OnceLock};

use akio_http::{
    Context, Detached, Headers, Method,
    client::{Client, ClientRequest},
    message::Response,
};

fn is_hop_by_hop(name: &str) -> bool {
    name.eq_ignore_ascii_case("connection")
        || name.eq_ignore_ascii_case("keep-alive")
        || name.eq_ignore_ascii_case("proxy-authenticate")
        || name.eq_ignore_ascii_case("proxy-authorization")
        || name.eq_ignore_ascii_case("te")
        || name.eq_ignore_ascii_case("trailers")
        || name.eq_ignore_ascii_case("transfer-encoding")
        || name.eq_ignore_ascii_case("upgrade")
}

fn forward_upstream(client: &Client, req: ClientRequest, detached: Detached) {
    client.request(req, move |res| match res {
        Ok(r) => {
            let mut resp = Response::new(r.status);
            let mut headers = Headers::new();
            for (k, v) in r.headers.iter() {
                if !is_hop_by_hop(k) && !k.eq_ignore_ascii_case("content-length") {
                    headers.append(k, v);
                }
            }
            resp.headers = headers;
            resp.body = r.body;
            detached.respond(resp);
        }
        Err(_) => detached.respond(Response::new(502)),
    });
}

pub fn proxy(ctx: &mut Context, client_cell: &Arc<OnceLock<Client>>) {
    let Some(client) = client_cell.get().cloned() else {
        ctx.respond(Response::new(503));
        return;
    };
    let req = ctx.req();
    let method = req.method.clone();
    let target = req.target.clone();
    let needs_auth = req.path().starts_with("/api/");
    let auth_header = req.headers.get("authorization").map(str::to_owned);

    let url = if target.starts_with('/') {
        format!("http://127.0.0.1:8080{target}")
    } else {
        format!("http://127.0.0.1:8080/{target}")
    };
    let mut upstream = ClientRequest::new(method, &url).body(req.body.clone());
    // Empty User-Agent suppresses akio-http's default User-Agent header.
    let mut has_ua = false;
    for (k, v) in req.headers.iter() {
        if is_hop_by_hop(k)
            || k.eq_ignore_ascii_case("host")
            || k.eq_ignore_ascii_case("content-length")
            || k.eq_ignore_ascii_case("x-user-id")
            || (needs_auth && k.eq_ignore_ascii_case("authorization"))
        {
            continue;
        }
        if k.eq_ignore_ascii_case("user-agent") {
            has_ua = true;
        }
        upstream.headers.append(k, v);
    }
    if !has_ua {
        upstream.headers.set("User-Agent", "");
    }

    let Some(detached) = ctx.detach() else { return };
    if needs_auth {
        let mut check = ClientRequest::new(Method::Get, "http://127.0.0.1:9090/_auth");
        check.headers.set("User-Agent", "");
        if let Some(token) = auth_header {
            check.headers.set("Authorization", token);
        }
        let client_next = client.clone();
        client.request(check, move |res| match res {
            Ok(verified) if verified.status == 200 => {
                let Some(uid) = verified.headers.get("x-user-id") else {
                    detached.respond(Response::new(502));
                    return;
                };
                upstream.headers.set("x-user-id", uid);
                forward_upstream(&client_next, upstream, detached);
            }
            Ok(_) => detached.respond(Response::new(401)),
            Err(_) => detached.respond(Response::new(502)),
        });
    } else {
        forward_upstream(&client, upstream, detached);
    }
}
