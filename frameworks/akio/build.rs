fn main() {
    println!("cargo:rerun-if-changed=benchmark.proto");
    let out = std::env::var("OUT_DIR").expect("OUT_DIR");
    akio_protobuf_build::compile(&["benchmark.proto"], &out)
        .expect("compile benchmark.proto");
}
