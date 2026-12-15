"""Ограниченный по времени запрос из Pod через Kubernetes API."""

import subprocess
import sys

kubeconfig, namespace, address = sys.argv[1:]
command = [
    "kubectl", "--kubeconfig", kubeconfig, "--context", "kind-qbit-ops",
    "-n", namespace, "exec", "probe", "--",
    "wget", "-T", "2", "-qO-", f"http://{address}:8080/",
]
try:
    result = subprocess.run(command, timeout=15, check=False)
except subprocess.TimeoutExpired:
    print("kubectl exec превысил 15 секунд", file=sys.stderr)
    sys.exit(125)
sys.exit(result.returncode)
