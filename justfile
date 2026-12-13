check:
    cargo fmt --all -- --check
    cargo clippy --workspace --all-targets --locked -- -D warnings
    cargo test --workspace --locked

build:
    cargo build --workspace --locked

kind-up:
    bash deploy/kind/cluster.sh up

kind-down:
    bash deploy/kind/cluster.sh down

kind-check:
    bash deploy/kind/check-network-policy.sh
