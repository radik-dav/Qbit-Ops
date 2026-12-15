#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/../.."
kubeconfig=.kube/qbit-ops
[[ -s "$kubeconfig" ]] || { echo "Сначала выполните just kind-up" >&2; exit 1; }
image=busybox:1.37.0@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec

kube() {
  kubectl --kubeconfig "$kubeconfig" --context kind-qbit-ops "$@"
}

namespaces=()
cleanup() {
  if (( ${#namespaces[@]} )); then
    kube delete namespace "${namespaces[@]}" --ignore-not-found --wait=true --timeout=120s >&2
  fi
}
trap cleanup EXIT

create_namespace() {
  kube create -o jsonpath='{.metadata.name}' -f - <<'YAML'
apiVersion: v1
kind: Namespace
metadata:
  generateName: qbit-netcheck-
YAML
}

first=$(create_namespace)
namespaces+=("$first")
second=$(create_namespace)
namespaces+=("$second")

for namespace in "${namespaces[@]}"; do
  kube -n "$namespace" apply -f - <<YAML
apiVersion: v1
kind: Pod
metadata:
  name: probe
spec:
  automountServiceAccountToken: false
  securityContext:
    runAsNonRoot: true
    runAsUser: 65534
    seccompProfile:
      type: RuntimeDefault
  containers:
    - name: probe
      image: $image
      command: [sh, -ec, 'echo qbit-netcheck > /tmp/index.html; exec httpd -f -p 8080 -h /tmp']
      securityContext:
        allowPrivilegeEscalation: false
        capabilities:
          drop: ["ALL"]
      readinessProbe:
        httpGet:
          path: /
          port: 8080
YAML
  kube -n "$namespace" wait pod/probe --for=condition=Ready --timeout=120s
done

first_ip=$(kube -n "$first" get pod probe -o jsonpath='{.status.podIP}')
second_ip=$(kube -n "$second" get pod probe -o jsonpath='{.status.podIP}')

request() {
  python3 deploy/kind/request.py "$kubeconfig" "$1" "$2"
}

expect_success() {
  local body
  body=$(request "$1" "$2")
  [[ "$body" == qbit-netcheck ]] || { echo "Контрольный HTTP-запрос не вернул ожидаемый ответ" >&2; return 1; }
}

expect_blocked() {
  local output
  for ((attempt=1; attempt<=10; attempt++)); do
    if output=$(request "$1" "$2" 2>&1); then
      sleep 1
    elif [[ "$output" == *'wget: download timed out'* ]]; then
      return 0
    else
      echo "Ошибка выполнения запроса: $output" >&2
      return 1
    fi
  done
  echo "NetworkPolicy не заблокировала межпроектный запрос" >&2
  return 1
}

deny() {
  kube -n "$1" apply -f - <<YAML
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: deny-all
spec:
  podSelector: {}
  policyTypes: [$2]
YAML
}

expect_success "$first" "$second_ip"
expect_success "$second" "$first_ip"
echo "Исходная связность между namespace подтверждена"

deny "$second" Ingress
expect_blocked "$first" "$second_ip"
expect_success "$second" "$first_ip"
deny "$second" 'Ingress, Egress'
expect_blocked "$second" "$first_ip"
deny "$first" 'Ingress, Egress'
expect_blocked "$first" "$second_ip"
expect_blocked "$second" "$first_ip"

expect_success "$first" 127.0.0.1
expect_success "$second" 127.0.0.1
echo "Межпроектные HTTP-запросы блокируются в обе стороны"
