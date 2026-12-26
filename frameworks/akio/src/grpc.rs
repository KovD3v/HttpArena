use akio_grpc::{Code, GrpcServer, Status};
use akio_protobuf::Message as PbMessage;

pub mod benchmark {
    akio_protobuf::include_proto!("benchmark");
}

pub fn server() -> GrpcServer {
    GrpcServer::new().unary("/benchmark.BenchmarkService/GetSum", |_md, req, sink| {
        match benchmark::SumRequest::decode(&req) {
            Ok(msg) => {
                let reply = benchmark::SumReply {
                    result: msg.a.wrapping_add(msg.b),
                    ..Default::default()
                };
                let mut out = Vec::with_capacity(reply.encoded_len());
                reply.encode(&mut out);
                sink.send(&out);
                sink.finish(Status::ok());
            }
            Err(_) => sink.finish(Status::new(Code::InvalidArgument, "bad SumRequest")),
        }
    })
}
