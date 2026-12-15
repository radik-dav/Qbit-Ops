#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/../.."
export KIND_EXPERIMENTAL_PROVIDER=docker
cluster=qbit-ops
config=deploy/kind/cluster.yaml
kubeconfig=.kube/qbit-ops
owner=.kube/qbit-ops-node-id
node_image=kindest/node:v1.34.11@sha256:44e222ee2132dab25ff87301682f89eb82c7880ea3a1bf543bfe9708fd08d67d
kindnet_image=kindest/kindnetd:v20260820-69b56db7@sha256:526969f0a1a7a788a7a96f53a4ad3b51607bde7bb2841edf52a02916e8d52650
umask 077

verify_owner() {
  [[ -f "$owner" ]] || { echo "Не найден маркер владельца кластера. Проверьте кластер вручную." >&2; return 1; }
  local actual
  actual=$(docker inspect --format '{{.Id}}' "$cluster-control-plane")
  [[ "$(cat "$owner")" == "$actual" ]] || { echo "Маркер не соответствует контейнеру кластера." >&2; return 1; }
}

case "${1:-}" in
  up)
    clusters=$(kind get clusters)
    mkdir -p .kube
    if grep -Fxq "$cluster" <<< "$clusters"; then
      verify_owner
      current=$(docker inspect --format '{{.Config.Image}}' "$cluster-control-plane")
      if [[ "$current" != "$node_image" ]]; then
        echo "Образ существующего кластера отличается от закреплённого. Проверьте кластер перед пересозданием." >&2
        exit 1
      fi
      if [[ -e "$kubeconfig" ]]; then chmod 600 "$kubeconfig"; fi
      kind export kubeconfig --name "$cluster" --kubeconfig "$kubeconfig"
    else
      if [[ -e "$kubeconfig" || -e "$owner" ]]; then
        echo "Найдены файлы предыдущего кластера. Проверьте их вручную." >&2
        exit 1
      fi
      kind create cluster --name "$cluster" --config "$config" --image "$node_image" --kubeconfig "$kubeconfig" --wait 120s
      docker inspect --format '{{.Id}}' "$cluster-control-plane" > "$owner"
    fi
    kubectl --kubeconfig "$kubeconfig" wait --for=condition=Ready node --all --timeout=120s
    kubectl --kubeconfig "$kubeconfig" -n kube-system set image daemonset/kindnet kindnet-cni="$kindnet_image"
    kubectl --kubeconfig "$kubeconfig" -n kube-system rollout status daemonset/kindnet --timeout=120s
    ;;
  down)
    clusters=$(kind get clusters)
    if grep -Fxq "$cluster" <<< "$clusters"; then
      verify_owner
      kind delete cluster --name "$cluster" --kubeconfig "$kubeconfig"
      rm -f "$kubeconfig" "$owner"
    elif [[ -e "$owner" || -e "$kubeconfig" ]]; then
      echo "Кластер отсутствует, но остались локальные файлы. Проверьте их вручную." >&2
      exit 1
    fi
    ;;
  *)
    echo "Использование: $0 up|down" >&2
    exit 2
    ;;
esac
