#!/usr/bin/env python3
"""Профили инфраструктуры Qbit-Ops на kind: up, down, check, measure."""
import argparse
import json
import os
import pathlib
import re
import secrets
import subprocess
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHART = ROOT / "deploy/helm/qbit-ops"
RELEASE = NAMESPACE = "qbit-ops"
KUBECONFIG = ROOT / ".kube/qbit-ops"
CREDENTIALS = ROOT / ".kube/qbit-ops-credentials.yaml"
GARAGE_KEY_FILE = ROOT / ".kube/qbit-ops-garage-key.json"
GARAGE_BUCKET = "qbit-ops"
GARAGE_KEY = "qbit-ops"
COMPONENTS = {
    "full": {"platform", "postgresql", "garage", "keycloak", "kafka"},
    "lite": {"platform", "postgresql", "garage", "keycloak"},
}
NODE = "qbit-ops-control-plane"
CHECK_IMAGE = "busybox:1.37.0@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec"
HEADROOM_NAMESPACE = "qbit-ops-headroom"
SETTLE_SECONDS = 120
UNITS = {"Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4}


class Failure(Exception):
    pass


def call(command, check=True, timeout=None, capture=True, stdin=None):
    result = subprocess.run(command, text=True, capture_output=capture, timeout=timeout, input=stdin)
    if check and result.returncode != 0:
        detail = (result.stderr or "").strip() if capture else ""
        raise Failure(f"`{' '.join(command[:3])}` завершился с кодом {result.returncode}\n{detail}")
    return result


def kube(*args, **kwargs):
    return call(["kubectl", f"--kubeconfig={KUBECONFIG}", *args], **kwargs)


def helm(*args, **kwargs):
    return call(["helm", f"--kubeconfig={KUBECONFIG}", *args], **kwargs)


def release_installed():
    return helm("status", RELEASE, "--namespace", NAMESPACE, check=False).returncode == 0


def installed_profile():
    result = kube("get", "configmap", "qbit-ops-platform", "--namespace", NAMESPACE,
                  "-o", "jsonpath={.metadata.labels.qbit-ops\\.local/profile}", check=False)
    if result.returncode != 0:
        raise Failure("Релиз не установлен. Выполните `just up <full|lite>`.")
    return result.stdout.strip()


def ensure_credentials():
    if CREDENTIALS.exists():
        return
    if release_installed():
        raise Failure("Файл секретов утерян, а релиз установлен. Выполните `just down` и повторите `up`: данные будут пересозданы.")
    content = "\n".join([
        "postgresql:",
        f'  password: "{secrets.token_hex(24)}"',
        "garage:",
        f'  adminToken: "{secrets.token_hex(24)}"',
        f'  rpcSecret: "{secrets.token_hex(32)}"',
        "keycloak:",
        f'  adminPassword: "{secrets.token_urlsafe(24)}"',
        "kafka:",
        f'  clusterId: "{secrets.token_urlsafe(16)}"',
        "",
    ])
    descriptor = os.open(CREDENTIALS, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(content)


def restart_stalled():
    if not release_installed():
        return
    deployments = json.loads(kube("get", "deployments", "--namespace", NAMESPACE, "-o", "json").stdout)["items"]
    for deployment in deployments:
        stalled = any(condition.get("type") == "Progressing" and condition.get("reason") == "ProgressDeadlineExceeded"
                      for condition in deployment["status"].get("conditions", []))
        if stalled:
            kube("rollout", "restart", f"deployment/{deployment['metadata']['name']}")
            print(f"Перевыкат {deployment['metadata']['name']} возобновлён.", flush=True)


def up(profile):
    print("Проверка кластера kind.", flush=True)
    call(["bash", "deploy/kind/cluster.sh", "up"], capture=False)
    ensure_credentials()
    restart_stalled()
    print(f"Установка профиля {profile}.", flush=True)
    helm("upgrade", "--install", RELEASE, str(CHART), "--namespace", NAMESPACE, "--create-namespace",
         "-f", str(CHART / "profiles" / f"{profile}.yaml"), "-f", str(CREDENTIALS),
         "--wait", "--timeout", "10m")
    for component in sorted(COMPONENTS["full"] - COMPONENTS[profile]):
        kube("wait", "--namespace", NAMESPACE, "--for=delete", "pod",
             "--selector", f"app.kubernetes.io/component={component}", "--timeout", "120s")
    bootstrap_garage()
    print(f"Профиль {profile} установлен в namespace {NAMESPACE}.")


def garage(*args, attempts=1):
    for attempt in range(attempts):
        result = garage_call(*args)
        if result.returncode == 0:
            return result.stdout
        if attempt == attempts - 1:
            raise Failure(f"`garage {args[0]}` завершился с кодом {result.returncode}\n{result.stderr.strip()}")
        time.sleep(5)


def garage_call(*args):
    return kube("exec", "--namespace", NAMESPACE, "deploy/garage", "--",
                "/garage", "-c", "/etc/garage.toml", *args, timeout=60, check=False)


def config_value(name):
    escaped = name.replace(".", "\\.")
    value = kube("get", "configmap", "qbit-ops-platform", "--namespace", NAMESPACE,
                 "-o", f"jsonpath={{.data.{escaped}}}").stdout.strip()
    if not value:
        raise Failure(f"В ConfigMap qbit-ops-platform отсутствует {name}.")
    return value


def bootstrap_garage():
    if "NO ROLE ASSIGNED" in garage("status", attempts=13):
        node_id = re.match(r"[0-9a-f]{64}(?=@)", garage("node", "id"))
        if node_id is None:
            raise Failure("Garage не вернул идентификатор узла.")
        garage("layout", "assign", "-z", "local", "-c", "10G", node_id[0])
        garage("layout", "apply", "--version", "1")
        print("Раскладка Garage назначена.")
    bucket = config_value("storage.bucket")
    if garage_call("bucket", "info", bucket).returncode != 0:
        garage("bucket", "create", bucket)
    if garage_call("key", "info", GARAGE_KEY).returncode != 0:
        garage("key", "create", GARAGE_KEY)
    garage("bucket", "allow", bucket, "--key", GARAGE_KEY, "--read", "--write")
    garage("bucket", "set-quotas", bucket, "--max-size", config_value("storage.bucketQuotaBytes"))
    credential = {
        "accessKeyId": garage("key", "info", "--key-id", GARAGE_KEY).strip(),
        "secretAccessKey": garage("key", "info", "--secret-key", GARAGE_KEY).strip(),
        "bucket": bucket,
        "region": "garage",
    }
    if not credential["accessKeyId"] or not credential["secretAccessKey"]:
        raise Failure("Garage не вернул ключ S3.")
    descriptor = os.open(GARAGE_KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        json.dump(credential, handle, indent=2)
        handle.write("\n")
    print(f"Бакет {bucket} и ключ S3 {GARAGE_KEY} готовы.")


def down():
    if release_installed():
        helm("uninstall", RELEASE, "--namespace", NAMESPACE, "--wait", "--timeout", "2m")
        kube("delete", "namespace", NAMESPACE, "--wait", "--timeout", "120s")
        CREDENTIALS.unlink(missing_ok=True)
        GARAGE_KEY_FILE.unlink(missing_ok=True)
        print("Релиз, данные и локальные секреты удалены. Кластер kind сохранён.")
    else:
        CREDENTIALS.unlink(missing_ok=True)
        GARAGE_KEY_FILE.unlink(missing_ok=True)
        print("Релиз не установлен.")


def render(profile, extra=()):
    return helm("template", RELEASE, str(CHART), "--namespace", NAMESPACE,
                "-f", str(CHART / "profiles" / f"{profile}.yaml"),
                "--set", "postgresql.password=check", "--set", "garage.adminToken=check",
                "--set", "garage.rpcSecret=check", "--set", "keycloak.adminPassword=check",
                "--set", "kafka.clusterId=check", *extra, check=False)


def rendered_components(rendered):
    found = set()
    for document in re.split(r"^---$", rendered, flags=re.M):
        component = re.search(r"^ +app\.kubernetes\.io/component: (\S+)", document, re.M)
        if component:
            found.add(component[1])
    return found


def check_render():
    for profile, components in COMPONENTS.items():
        result = render(profile)
        if result.returncode != 0:
            raise Failure(f"Профиль {profile} не рендерится.\n{result.stderr.strip()}")
        actual = rendered_components(result.stdout)
        if actual != components:
            raise Failure(f"Профиль {profile}: ожидались компоненты {sorted(components)}, получены {sorted(actual)}")
        relay = re.search(r'^  relay\.enabled: "(true|false)"', result.stdout, re.M)
        expected = "true" if "kafka" in components else "false"
        if relay is None or relay[1] != expected:
            raise Failure(f"Профиль {profile}: relay.enabled должен быть {expected}")
        limits = {}
        for key in ("outbox.maxPendingRows", "outbox.stopReserveRows",
                    "storage.bucketQuotaBytes", "storage.stopReserveBytes", "storage.nodeFreeReserveBytes",
                    "artifacts.maxSizeBytes", "artifacts.checkParallelism", "artifacts.verifierTempBytes"):
            match = re.search(rf'^  {re.escape(key)}: "(\d+)"$', result.stdout, re.M)
            if match is None:
                raise Failure(f"Профиль {profile}: в ConfigMap отсутствует {key}")
            limits[key] = int(match[1])
        if f'  storage.bucket: "{GARAGE_BUCKET}"' not in result.stdout:
            raise Failure(f"Профиль {profile}: storage.bucket должен быть {GARAGE_BUCKET}")
        if limits["artifacts.verifierTempBytes"] < limits["artifacts.maxSizeBytes"] * limits["artifacts.checkParallelism"]:
            raise Failure("Профиль " + profile + ": artifacts.verifierTempBytes меньше maxSizeBytes × checkParallelism")
        if limits["storage.bucketQuotaBytes"] <= limits["storage.stopReserveBytes"]:
            raise Failure(f"Профиль {profile}: storage.stopReserveBytes должен быть меньше квоты бакета")
        print(f"Рендер {profile}: {sorted(components)}, relay.enabled={expected}.")
    invalid = render("lite", ("--set", "relay.enabled=true"))
    if invalid.returncode == 0 or "relay.enabled" not in invalid.stderr:
        raise Failure("Облегчённый профиль не отклоняет включённый relay без Kafka.")


def check_live():
    profile = installed_profile()
    print(f"Установлен профиль {profile}.")
    pods = json.loads(kube("get", "pods", "--namespace", NAMESPACE, "-o", "json").stdout)["items"]
    present = {pod["metadata"]["labels"]["app.kubernetes.io/component"] for pod in pods}
    expected = COMPONENTS[profile] - {"platform"}
    if present != expected:
        raise Failure(f"В профиле {profile} найдены компоненты {sorted(present)}, ожидались {sorted(expected)}.")
    not_ready = [pod["metadata"]["name"] for pod in pods if not all(
        status["ready"] for status in pod["status"].get("containerStatuses", []))]
    if not_ready:
        raise Failure(f"Pod не готовы: {not_ready}")
    print(f"Pod готовы: {len(pods)}.")

    output = kube("exec", "--namespace", NAMESPACE, "deploy/postgresql", "--",
                  "pg_isready", "-U", "qbit", "-d", "qbit").stdout
    if "accepting connections" not in output:
        raise Failure(f"PostgreSQL не принимает подключения: {output.strip()}")
    print("PostgreSQL принимает подключения.")

    for service, port, path, expected in (
        ("garage", 3900, "/", "(Forbidden)"),
        ("garage", 3903, "/health", "fully operational"),
        ("keycloak", 8080, "/realms/master/.well-known/openid-configuration", '"issuer"'),
    ):
        result = kube("get", "--raw", f"/api/v1/namespaces/{NAMESPACE}/services/{service}:{port}/proxy{path}", check=False)
        response = result.stdout + result.stderr
        if expected not in response:
            raise Failure(f"{service}:{port}{path} вернул код {result.returncode}: {response.strip()[:200]}")
        print(f"{service}:{port}{path} отвечает.")
    if not GARAGE_KEY_FILE.exists():
        raise Failure("Не найден локальный ключ S3. Выполните `just up <full|lite>`.")
    bucket = config_value("storage.bucket")
    garage("bucket", "info", bucket)
    print(f"Garage: бакет {bucket} и ключ S3 готовы.")

    if "kafka" in COMPONENTS[profile]:
        topic = "qbit-ops-check"
        command = ["exec", "--namespace", NAMESPACE, "deploy/kafka", "--",
                   "/opt/kafka/bin/kafka-topics.sh", "--bootstrap-server", "localhost:9092"]
        kube(*command, "--create", "--if-not-exists", "--topic", topic, timeout=120)
        try:
            topics = kube(*command, "--list", timeout=120).stdout.split()
            if topic not in topics:
                raise Failure(f"Kafka не вернула созданный топик: {topics}")
        finally:
            kube(*command, "--delete", "--topic", topic, timeout=120)
        print(f"Kafka создаёт и удаляет топик, всего топиков: {len(topics)}.")
    check_headroom()


def parse_quantity(value):
    match = re.fullmatch(r"(\d+)(m|Ki|Mi|Gi|Ti)?", value)
    if match[2] == "m":
        return int(match[1]) / 1000
    return int(match[1]) * UNITS.get(match[2], 1)


def format_size(value):
    if value >= 1024**3:
        return f"{value / 1024**3:.2f} ГиБ"
    if value >= 1024**2:
        return f"{value / 1024**2:.0f} МиБ"
    return f"{value / 1024:.0f} КиБ"


def resources():
    node = json.loads(kube("get", "node", NODE, "-o", "json").stdout)
    allocatable = {name: parse_quantity(value) for name, value in node["status"]["allocatable"].items()
                   if name in ("cpu", "memory")}
    pods = json.loads(kube("get", "pods", "--all-namespaces", "-o", "json").stdout)["items"]
    requested = {"cpu": 0, "memory": 0}
    for pod in pods:
        if pod["status"].get("phase") in ("Succeeded", "Failed"):
            continue
        for container in pod["spec"]["containers"]:
            for name, value in container.get("resources", {}).get("requests", {}).items():
                if name in requested:
                    requested[name] += parse_quantity(value)
    return node, allocatable, requested, pods


def check_headroom():
    _, allocatable, requested, _ = resources()
    cpu = allocatable["cpu"] - requested["cpu"] - 0.5
    memory = allocatable["memory"] - requested["memory"] - 256 * 1024**2
    if cpu < 0.5 or memory < 256 * 1024**2:
        raise Failure("Недостаточно свободных ресурсов для контрольного Job.")
    manifest = {
        "apiVersion": "batch/v1", "kind": "Job",
        "metadata": {"name": "headroom", "namespace": HEADROOM_NAMESPACE},
        "spec": {"backoffLimit": 0, "ttlSecondsAfterFinished": 60, "activeDeadlineSeconds": 120,
                 "template": {"spec": {"restartPolicy": "Never", "containers": [{
                     "name": "headroom", "image": CHECK_IMAGE,
                     "command": ["true"],
                     "resources": {"requests": {"cpu": f"{int(cpu * 1000)}m", "memory": f"{int(memory // 1024**2)}Mi"}}}]}}},
    }
    kube("create", "namespace", HEADROOM_NAMESPACE)
    try:
        kube("apply", "-f", "-", stdin=json.dumps(manifest))
        kube("wait", "--namespace", HEADROOM_NAMESPACE, "--for=condition=complete", "job/headroom",
             "--timeout", "120s")
        print(f"Контрольный Job выполнен с запросом CPU {int(cpu * 1000)}m и памяти {format_size(memory)}.")
    except Failure:
        events = kube("get", "events", "--namespace", HEADROOM_NAMESPACE, "--sort-by=.lastTimestamp", check=False)
        raise Failure(f"Контрольный Job не завершён.\n{events.stdout.strip()}")
    finally:
        kube("delete", "namespace", HEADROOM_NAMESPACE, "--wait", "--timeout", "120s", "--ignore-not-found")


def measure():
    profile = installed_profile()
    print(f"Профиль {profile}. Замер через {SETTLE_SECONDS} секунд после запуска команды.", flush=True)
    time.sleep(SETTLE_SECONDS)
    _, allocatable, requested, _ = resources()
    summary = json.loads(kube("get", "--raw", f"/api/v1/nodes/{NODE}/proxy/stats/summary").stdout)
    working = {(pod["podRef"]["namespace"], pod["podRef"]["name"]): pod["memory"]["workingSetBytes"]
               for pod in summary["pods"]}
    print(f"\nПрофиль `{profile}`, рабочий набор через {SETTLE_SECONDS} с после готовности Pod.\n")
    print("| Источник | Память |")
    print("|---|---|")
    for namespace in sorted({pod_namespace for pod_namespace, _ in working}):
        total = sum(value for (pod_namespace, _), value in working.items() if pod_namespace == namespace)
        print(f"| Pod в `{namespace}` | {format_size(total)} |")
    print(f"| Узел целиком | {format_size(summary['node']['memory']['workingSetBytes'])} |")
    print(f"| Доступно на узле | {format_size(summary['node']['memory']['availableBytes'])} |")
    print(f"| Запрошено всеми Pod из {format_size(allocatable['memory'])} | {format_size(requested['memory'])} |")
    print("\n| Pod | Рабочий набор |")
    print("|---|---|")
    for (pod_namespace, name), value in sorted(working.items(), key=lambda item: -item[1]):
        print(f"| `{name}` ({pod_namespace}) | {format_size(value)} |")
    print("\n| Раздел | Размер | Занято | Свободно |")
    print("|---|---|---|---|")
    fs = summary["node"]["fs"]
    print(f"| Диск узла | {format_size(fs['capacityBytes'])} | {format_size(fs['usedBytes'])} | {format_size(fs['availableBytes'])} |")
    claims = json.loads(kube("get", "persistentvolumeclaims", "--namespace", NAMESPACE, "-o", "json").stdout)["items"]
    for claim in claims:
        path = kube("get", "persistentvolume", claim["spec"]["volumeName"], "-o", "jsonpath={.spec.hostPath.path}").stdout.strip()
        used = int(call(["docker", "exec", NODE, "du", "-sk", path]).stdout.split()[0]) * 1024
        print(f"| PVC `{claim['metadata']['name']}` | {format_size(parse_quantity(claim['status']['capacity']['storage']))} | {format_size(used)} | {format_size(fs['availableBytes'])} |")
    vm = call(["docker", "info", "--format", "{{.MemTotal}}"]).stdout.strip()
    print(f"\nПамять VM Docker Desktop: {format_size(int(vm))}.")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("down", "check", "measure"):
        actions.add_parser(name)
    up_parser = actions.add_parser("up")
    up_parser.add_argument("profile", choices=COMPONENTS)
    args = parser.parse_args()
    try:
        if args.action == "up":
            up(args.profile)
        elif args.action == "down":
            down()
        elif args.action == "check":
            check_render()
            check_live()
        else:
            measure()
    except Failure as error:
        raise SystemExit(f"Ошибка: {error}")
    except subprocess.TimeoutExpired as error:
        raise SystemExit(f"Ошибка: `{error.cmd[0]}` превысил предел времени {error.timeout} с.")


if __name__ == "__main__":
    main()
