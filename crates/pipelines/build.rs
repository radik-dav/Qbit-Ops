fn main() -> Result<(), Box<dyn std::error::Error>> {
    let root = "../../api/proto";
    let file = format!("{root}/qbit/ops/pipeline/v1/pipeline.proto");
    println!("cargo:rerun-if-changed={file}");

    prost_build::Config::new()
        .protoc_executable(protoc_bin_vendored::protoc_bin_path()?)
        .compile_protos(&[file.as_str()], &[root])?;
    Ok(())
}
