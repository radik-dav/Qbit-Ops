mod canonical;
mod graph;
mod json;
mod model;

use std::fmt;

use sha2::{Digest, Sha256};

pub mod proto {
    include!(concat!(env!("OUT_DIR"), "/qbit.ops.pipeline.v1.rs"));
}

pub const SCHEMA: &str = "qbit.ops.pipeline.v1";

/// Пределы ресурсов одного шага.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Limits {
    pub cpu_millis: u32,
    pub memory_mib: u32,
    pub gpu: u32,
}

#[derive(Debug, Eq, PartialEq)]
pub struct CanonicalPipeline {
    pub schema: &'static str,
    pub bytes: Vec<u8>,
    pub sha256: String,
}

#[derive(Debug, Eq, PartialEq)]
pub struct ValidationError {
    pub code: &'static str,
    /// JSON Pointer. Пустая строка указывает на корень документа.
    pub path: String,
    pub step_id: Option<String>,
    pub port: Option<String>,
}

impl fmt::Display for ValidationError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(formatter, "{} at {:?}", self.code, self.path)
    }
}

impl std::error::Error for ValidationError {}

type Result<T> = std::result::Result<T, ValidationError>;

#[derive(Clone, Default)]
struct Location<'a> {
    path: String,
    step_id: Option<&'a str>,
    port: Option<&'a str>,
}

impl Location<'_> {
    fn child(&self, field: &str) -> Self {
        Self {
            path: format!(
                "{}/{}",
                self.path,
                field.replace('~', "~0").replace('/', "~1")
            ),
            ..self.clone()
        }
    }

    fn index(&self, index: usize) -> Self {
        self.child(&index.to_string())
    }

    fn error(&self, code: &'static str) -> ValidationError {
        ValidationError {
            code,
            path: self.path.clone(),
            step_id: self.step_id.map(str::to_owned),
            port: self.port.map(str::to_owned),
        }
    }
}

/// Проверяет исходный UTF-8 JSON и возвращает JCS и SHA-256 целого IR.
pub fn canonicalize(input: &[u8], limits: Limits) -> Result<CanonicalPipeline> {
    let source = json::parse(input)?;
    let pipeline = model::decode(&source, limits)?;
    graph::validate(&pipeline)?;
    let normalized = canonical::normalize(pipeline);
    let bytes = serde_json_canonicalizer::to_vec(&normalized)
        .map_err(|_| Location::default().error("canonicalization_error"))?;
    let sha256 = format!("{:x}", Sha256::digest(&bytes));

    Ok(CanonicalPipeline {
        schema: SCHEMA,
        bytes,
        sha256,
    })
}
