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

up profile="full":
    python3 deploy/helm/infra.py up "{{profile}}"

down:
    python3 deploy/helm/infra.py down

infra-check:
    python3 deploy/helm/infra.py check

infra-measure:
    python3 deploy/helm/infra.py measure

s3-measure:
    python3 deploy/helm/s3_measure.py
