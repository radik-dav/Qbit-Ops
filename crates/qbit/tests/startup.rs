use std::process::Command;

fn qbit() -> Command {
    let mut command = Command::new(env!("CARGO_BIN_EXE_qbit"));
    command.env_remove("QBIT_API_BIND");
    command
}

#[test]
fn selects_each_role() {
    for role in ["api", "orchestrator", "provisioner"] {
        let output = qbit().arg(role).output().unwrap();
        assert!(output.status.success());
        assert!(String::from_utf8_lossy(&output.stdout).contains(role));
    }
}

#[test]
fn accepts_explicit_api_address() {
    let output = qbit()
        .arg("api")
        .env("QBIT_API_BIND", "[::1]:9090")
        .output()
        .unwrap();
    assert!(output.status.success());
    assert!(String::from_utf8_lossy(&output.stdout).contains("[::1]:9090"));
}

#[test]
fn rejects_bad_config_without_disclosing_its_value() {
    let secret = "sample-secret-used-by-test";
    let output = qbit()
        .arg("api")
        .env("QBIT_API_BIND", secret)
        .output()
        .unwrap();
    assert_eq!(output.status.code(), Some(2));
    assert!(output.stdout.is_empty());
    let error = String::from_utf8_lossy(&output.stderr);
    assert!(error.contains("QBIT_API_BIND"));
    assert!(!error.contains(secret));
}

#[test]
fn rejects_unknown_role_without_echoing_arguments() {
    let secret = "sample-secret-used-by-test";
    let output = qbit().arg(secret).output().unwrap();
    assert_eq!(output.status.code(), Some(2));
    assert!(output.stdout.is_empty());
    let error = String::from_utf8_lossy(&output.stderr);
    assert!(error.contains("api, orchestrator"));
    assert!(!error.contains(secret));
}
