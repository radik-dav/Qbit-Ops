use std::{fs, path::Path};

use qbit_pipelines::{Limits, canonicalize};
use serde_json::Value;

#[test]
fn shared_contract() {
    let fixtures = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../api/proto/fixtures");
    let manifest: Value =
        serde_json::from_slice(&fs::read(fixtures.join("cases.json")).unwrap()).unwrap();
    let limits = Limits {
        cpu_millis: manifest["limits"]["cpu_millis"]
            .as_u64()
            .unwrap()
            .try_into()
            .unwrap(),
        memory_mib: manifest["limits"]["memory_mib"]
            .as_u64()
            .unwrap()
            .try_into()
            .unwrap(),
        gpu: manifest["limits"]["gpu"]
            .as_u64()
            .unwrap()
            .try_into()
            .unwrap(),
    };

    for case in manifest["valid"].as_array().unwrap() {
        let name = &case["name"];
        let input = fs::read(fixtures.join(case["input"].as_str().unwrap())).unwrap();
        let expected = fs::read(fixtures.join(case["canonical"].as_str().unwrap())).unwrap();
        let result = canonicalize(&input, limits).unwrap_or_else(|error| panic!("{name}: {error}"));
        assert_eq!(result.schema, "qbit.ops.pipeline.v1", "{name}");
        assert_eq!(result.bytes, expected, "{name}");
        assert_eq!(result.sha256, case["sha256"].as_str().unwrap(), "{name}");
        assert_eq!(
            canonicalize(&result.bytes, limits).unwrap(),
            result,
            "{name}"
        );
    }

    for case in manifest["invalid"].as_array().unwrap() {
        let name = &case["name"];
        let input = fs::read(fixtures.join(case["input"].as_str().unwrap())).unwrap();
        let error = match canonicalize(&input, limits) {
            Err(error) => error,
            Ok(_) => panic!("{name}: invalid IR accepted"),
        };
        assert_eq!(error.code, case["code"].as_str().unwrap(), "{name}");
        assert_eq!(error.path, case["path"].as_str().unwrap(), "{name}");
        assert_eq!(error.step_id.as_deref(), case["step_id"].as_str(), "{name}");
        assert_eq!(error.port.as_deref(), case["port"].as_str(), "{name}");
        for secret in ["SECRET_COMMAND", "SECRET_PARAMETER"] {
            assert!(!format!("{error} {error:?}").contains(secret), "{name}");
        }
    }
}
