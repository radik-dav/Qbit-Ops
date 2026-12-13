#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/../.."
export KIND_EXPERIMENTAL_PROVIDER=docker
cluster=qbit-ops
config=deploy/kind/cluster.yaml
kubeconfig=.kube/qbit-ops

case "${1:-}" in
  up)
    clusters=$(kind get clusters)
    mkdir -p .kube
    if grep -Fxq "$cluster" <<< "$clusters"; then
      expected=$(awk '$1 == "image:" {print $2}' "$config")
      current=$(docker inspect --format '{{.Config.Image}}' "$cluster-control-plane")
      if [[ "$current" != "$expected" ]]; then
        echo "Образ существующего кластера отличается от cluster.yaml. Проверьте кластер перед пересозданием." >&2
        exit 1
      fi
      kind export kubeconfig --name "$cluster" --kubeconfig "$kubeconfig"
    else
      kind create cluster --name "$cluster" --config "$config" --kubeconfig "$kubeconfig" --wait 120s
    fi
    kubectl --kubeconfig "$kubeconfig" wait --for=condition=Ready node --all --timeout=120s
    kubectl --kubeconfig "$kubeconfig" -n kube-system rollout status daemonset/kindnet --timeout=120s
    ;;
  down)
    kind delete cluster --name "$cluster" --kubeconfig "$kubeconfig"
    rm -f "$kubeconfig"
    ;;
  *)
    echo "Использование: $0 up|down" >&2
    exit 2
    ;;
esac
