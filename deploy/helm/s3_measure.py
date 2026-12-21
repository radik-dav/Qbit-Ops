#!/usr/bin/env python3
"""Замер S3 Garage: загрузка, чтение, повторный PUT, проверка и пиковое место на диске."""
import argparse
import datetime
import hashlib
import hmac
import http.client
import json
import os
import pathlib
import random
import socket
import subprocess
import tempfile
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parents[2]
KUBECONFIG = ROOT / ".kube/qbit-ops"
KEY_FILE = ROOT / ".kube/qbit-ops-garage-key.json"
NODE = "qbit-ops-control-plane"
NAMESPACE = "qbit-ops"
EMPTY_SHA = hashlib.sha256(b"").hexdigest()
CHUNK = 1024 * 1024
DEFAULT_SIZES = "1,16,64,256"
DEFAULT_PARALLEL = "1,2,4"
GARAGE_GC_SECONDS = 600


class Failure(Exception):
    pass


def run(command, check=True, capture=True):
    result = subprocess.run(command, text=True, capture_output=capture)
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise Failure(f"`{' '.join(command[:4])}` завершился с кодом {result.returncode}\n{detail}")
    return result


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def garage_pvc_path():
    volume = run(["kubectl", f"--kubeconfig={KUBECONFIG}", "--namespace", NAMESPACE,
                  "get", "persistentvolumeclaim", "garage", "-o", "jsonpath={.spec.volumeName}"]).stdout.strip()
    if not volume:
        raise Failure("PVC garage не найден. Выполните `just up <full|lite>`.")
    path = run(["kubectl", f"--kubeconfig={KUBECONFIG}", "get", "persistentvolume", volume,
                "-o", "jsonpath={.spec.hostPath.path}"]).stdout.strip()
    if not path:
        raise Failure(f"PVC garage не использует local-path: {volume}")
    return path


def pvc_used_kib(path):
    result = run(["docker", "exec", NODE, "du", "-sk", path], check=False)
    if result.returncode != 0:
        return None
    return int(result.stdout.split()[0])


class DiskSampler(threading.Thread):
    def __init__(self, path, interval=0.2):
        super().__init__(daemon=True)
        self.path = path
        self.interval = interval
        self.samples = []
        self._stop = threading.Event()

    def run(self):
        while not self._stop.is_set():
            self.sample()
            self._stop.wait(self.interval)

    def sample(self):
        value = pvc_used_kib(self.path)
        if value is not None:
            self.samples.append(value)
        return value

    def peak(self):
        return max(self.samples) if self.samples else 0

    def stop(self):
        self._stop.set()
        self.join()
        self.sample()


class S3Client:
    def __init__(self, credential, port):
        self.host = "127.0.0.1"
        self.port = port
        self.bucket = credential["bucket"]
        self.region = credential["region"]
        self.access_key = credential["accessKeyId"]
        self.secret_key = credential["secretAccessKey"]

    def _uri(self, key):
        segments = key.split("/")
        return "/" + urllib.parse.quote(self.bucket, safe="-_.~") + "/" + \
            "/".join(urllib.parse.quote(segment, safe="-_.~") for segment in segments)

    def _sign(self, method, key, payload_hash):
        now = datetime.datetime.now(datetime.timezone.utc)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now.strftime("%Y%m%d")
        host = f"{self.host}:{self.port}"
        canonical_headers = (
            f"host:{host}\n"
            f"x-amz-content-sha256:{payload_hash}\n"
            f"x-amz-date:{amz_date}\n"
        )
        signed_headers = "host;x-amz-content-sha256;x-amz-date"
        canonical_request = "\n".join([
            method, self._uri(key), "", canonical_headers, signed_headers, payload_hash,
        ])
        scope = f"{date_stamp}/{self.region}/s3/aws4_request"
        string_to_sign = "\n".join([
            "AWS4-HMAC-SHA256", amz_date, scope,
            hashlib.sha256(canonical_request.encode()).hexdigest(),
        ])
        signing_key = ("AWS4" + self.secret_key).encode()
        for part in (date_stamp, self.region, "s3", "aws4_request"):
            signing_key = hmac.new(signing_key, part.encode(), hashlib.sha256).digest()
        signature = hmac.new(signing_key, string_to_sign.encode(), hashlib.sha256).hexdigest()
        authorization = (
            f"AWS4-HMAC-SHA256 Credential={self.access_key}/{scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        )
        return {
            "Host": host,
            "x-amz-content-sha256": payload_hash,
            "x-amz-date": amz_date,
            "Authorization": authorization,
        }

    def _start(self, method, key, payload_hash, headers):
        connection = http.client.HTTPConnection(self.host, self.port, timeout=600)
        connection.putrequest(method, self._uri(key), skip_host=True, skip_accept_encoding=True)
        for name, value in headers.items():
            connection.putheader(name, value)
        connection.endheaders()
        return connection

    def _finish(self, connection, method, key, allowed=(200, 201, 204)):
        response = connection.getresponse()
        body = response.read()
        connection.close()
        if response.status not in allowed:
            raise Failure(f"{method} {key}: HTTP {response.status} {body[:300]!r}")
        return body

    def put_file(self, key, path, digest):
        size = os.path.getsize(path)
        headers = self._sign("PUT", key, digest)
        headers["Content-Length"] = str(size)
        connection = self._start("PUT", key, digest, headers)
        with open(path, "rb") as handle:
            while True:
                chunk = handle.read(CHUNK)
                if not chunk:
                    break
                connection.send(chunk)
        self._finish(connection, "PUT", key)

    def get_to_file(self, key, path):
        payload_hash = EMPTY_SHA
        headers = self._sign("GET", key, payload_hash)
        connection = self._start("GET", key, payload_hash, headers)
        response = connection.getresponse()
        if response.status != 200:
            body = response.read()
            connection.close()
            raise Failure(f"GET {key}: HTTP {response.status} {body[:300]!r}")
        digest = hashlib.sha256()
        total = 0
        with open(path, "wb") as handle:
            while True:
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                handle.write(chunk)
                digest.update(chunk)
                total += len(chunk)
        connection.close()
        return total, digest.hexdigest()

    def delete(self, key):
        payload_hash = EMPTY_SHA
        headers = self._sign("DELETE", key, payload_hash)
        connection = self._start("DELETE", key, payload_hash, headers)
        self._finish(connection, "DELETE", key)


def wait_port(port, process, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            detail = process.stderr.read() if process.stderr else ""
            raise Failure(f"kubectl port-forward завершился: {detail.strip()}")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return
        except OSError:
            time.sleep(0.2)
    raise Failure(f"kubectl port-forward не открыл порт {port} за {timeout} с.")


def write_pattern(path, size, seed):
    rng = random.Random(seed)
    digest = hashlib.sha256()
    with open(path, "wb") as handle:
        remaining = size
        while remaining:
            data = rng.randbytes(min(CHUNK, remaining))
            handle.write(data)
            digest.update(data)
            remaining -= len(data)
    return digest.hexdigest()


def rate(size, seconds):
    return (size / 1024**2) / seconds if seconds > 0 else 0.0


def mib_from_kib(value):
    return value / 1024


def timed(function, *args):
    start = time.perf_counter()
    result = function(*args)
    return result, time.perf_counter() - start


def delta_kib(value, baseline):
    return max(0, value - baseline)


def verification(client, temp_key, cas_key, verify_path, expected_digest, expected_size):
    """Сценарий проверки: GET временного объекта, сверка и PUT в CAS, удаление временного."""
    total, digest = client.get_to_file(temp_key, verify_path)
    if total != expected_size or digest != expected_digest:
        raise Failure(f"Проверка {temp_key}: размер {total}, хэш {digest}, ожидался {expected_size} и {expected_digest}")
    client.put_file(cas_key, verify_path, digest)
    client.delete(temp_key)


def parallel_run(function, count):
    with ThreadPoolExecutor(max_workers=count) as executor:
        futures = [executor.submit(function, index) for index in range(count)]
        for future in futures:
            future.result()


def measure(credential, args):
    port = free_port()
    forward = subprocess.Popen(
        ["kubectl", f"--kubeconfig={KUBECONFIG}", "--namespace", NAMESPACE,
         "port-forward", "--address=127.0.0.1", "service/garage", f"{port}:3900"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="qbit-s3-"))
    try:
        wait_port(port, forward)
        client = S3Client(credential, port)
        pvc_path = garage_pvc_path()
        initial = pvc_used_kib(pvc_path)
        if initial is None:
            raise Failure("Не удалось измерить PVC garage.")
        run_id = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        print(f"Бакет `{credential['bucket']}`, клиент: хост → kubectl port-forward → service/garage:3900.")
        print(f"PVC garage до замера: {mib_from_kib(initial):.1f} МиБ. "
              f"Замеры идут на одном PVC; блоки удалённых объектов Garage освобождает через "
              f"{GARAGE_GC_SECONDS // 60} минут после удаления.\n", flush=True)

        # Прогрев соединения и Garage небольшим файлом.
        warm_path = workdir / "warm.bin"
        warm_digest = write_pattern(warm_path, 1024 * 1024, 0)
        warm_key = f"temporary/measure/{run_id}/warm.bin"
        client.put_file(warm_key, warm_path, warm_digest)
        client.get_to_file(warm_key, workdir / "warm.verify")
        client.delete(warm_key)
        warm_path.unlink()
        warm_verify = workdir / "warm.verify"
        warm_verify.unlink()

        print("=== Файлы разного размера: PUT, GET, DELETE ===")
        print("| Размер | PUT, с | PUT, МиБ/с | GET, с | GET, МиБ/с | Пик PVC, МиБ | После DELETE, МиБ |")
        print("|---|---|---|---|---|---|---|")
        for size_mb in args.sizes:
            size = size_mb * 1024**2
            path = workdir / f"size-{size_mb}.bin"
            digest = write_pattern(path, size, seed=1000 + size_mb)
            key = f"temporary/measure/{run_id}/size-{size_mb}.bin"
            verify_path = workdir / "verify.bin"
            before = pvc_used_kib(pvc_path)
            sampler = DiskSampler(pvc_path)
            sampler.start()
            try:
                _, put_seconds = timed(client.put_file, key, path, digest)
                (got_size, got_digest), get_seconds = timed(client.get_to_file, key, verify_path)
                if got_size != size or got_digest != digest:
                    raise Failure(f"GET {key}: получено {got_size} байт и хэш {got_digest}, "
                                  f"ожидалось {size} и {digest}")
                client.delete(key)
            finally:
                sampler.stop()
            peak = delta_kib(sampler.peak(), before)
            after = delta_kib(pvc_used_kib(pvc_path), before)
            print(f"| {size_mb} МиБ | {put_seconds:.2f} | {rate(size, put_seconds):.0f} | "
                  f"{get_seconds:.2f} | {rate(size, get_seconds):.0f} | "
                  f"{mib_from_kib(peak):.1f} | {mib_from_kib(after):.1f} |", flush=True)
            path.unlink()
            verify_path.unlink()

        max_mb = max(args.sizes)
        max_size = max_mb * 1024**2
        print(f"\n=== Повторный PUT и проверка с публикацией в CAS, файл {max_mb} МиБ ===")
        path = workdir / f"repeat-{max_mb}.bin"
        digest = write_pattern(path, max_size, seed=2000 + max_mb)
        temp_key = f"temporary/measure/{run_id}/repeat-{max_mb}.bin"
        cas_key = f"projects/measure/cas/sha256/{digest}"
        before = pvc_used_kib(pvc_path)
        sampler = DiskSampler(pvc_path)
        sampler.start()
        repeated = []
        try:
            for _ in range(3):
                _, seconds = timed(client.put_file, temp_key, path, digest)
                repeated.append(seconds)
            after_repeats = pvc_used_kib(pvc_path)
            verify_path = workdir / "verify-cas.bin"
            _, check_seconds = timed(verification, client, temp_key, cas_key, verify_path,
                                     digest, max_size)
            settled = pvc_used_kib(pvc_path)
        finally:
            sampler.stop()
        peak = delta_kib(sampler.peak(), before)
        print(f"- Повторные PUT в один ключ `{temp_key}`: 3 раза, "
              f"{', '.join(f'{value:.2f}' for value in repeated)} с; "
              f"PVC вырос на {mib_from_kib(delta_kib(after_repeats, before)):.1f} МиБ "
              f"(перезапись не накапливает блоки).")
        print(f"- Проверка: GET временного объекта, сверка SHA-256, PUT в "
              f"`projects/measure/cas/sha256/<digest>`, удаление временного: {check_seconds:.2f} с.")
        print(f"- Пик PVC за сценарий: {mib_from_kib(peak):.1f} МиБ; после проверки до удаления CAS: "
              f"{mib_from_kib(delta_kib(settled, before)):.1f} МиБ.")
        client.delete(cas_key)
        after_cleanup = pvc_used_kib(pvc_path)
        print(f"- После удаления временного и CAS объектов: "
              f"{mib_from_kib(delta_kib(after_cleanup, before)):.1f} МиБ "
              f"(блоки остаются до фоновой сборки Garage).\n", flush=True)
        path.unlink()
        verify_path.unlink()

        print(f"=== Параллельные проверки файлов по {max_mb} МиБ ===")
        print("| Потоков | Время, с | Суммарно, МиБ/с | Пик PVC, МиБ | CAS после проверки, МиБ | После удаления, МиБ |")
        print("|---|---|---|---|---|---|")
        for streams in args.parallel:
            paths = {}
            digests = {}
            for worker in range(streams):
                path = workdir / f"parallel-{streams}-{worker}.bin"
                digests[worker] = write_pattern(path, max_size, seed=3000 + streams * 100 + worker)
                paths[worker] = path
            temp_keys = [f"temporary/measure/{run_id}/parallel-{streams}-{worker}.bin" for worker in range(streams)]
            cas_keys = [f"projects/measure/cas/sha256/{digests[worker]}" for worker in range(streams)]
            verify_paths = [workdir / f"verify-parallel-{streams}-{worker}.bin" for worker in range(streams)]
            before = pvc_used_kib(pvc_path)
            sampler = DiskSampler(pvc_path)
            sampler.start()

            def worker(index):
                client.put_file(temp_keys[index], paths[index], digests[index])
                verification(client, temp_keys[index], cas_keys[index], verify_paths[index],
                             digests[index], max_size)

            try:
                _, seconds = timed(parallel_run, worker, streams)
                settled = pvc_used_kib(pvc_path)
            finally:
                sampler.stop()
            peak = delta_kib(sampler.peak(), before)
            cas_delta = delta_kib(settled, before)
            for key in cas_keys:
                client.delete(key)
            after_cleanup = delta_kib(pvc_used_kib(pvc_path), before)
            print(f"| {streams} | {seconds:.2f} | {rate(max_size * streams, seconds):.0f} | "
                  f"{mib_from_kib(peak):.1f} | {mib_from_kib(cas_delta):.1f} | "
                  f"{mib_from_kib(after_cleanup):.1f} |", flush=True)
            for path in paths.values():
                path.unlink()
            for path in verify_paths:
                path.unlink()
        current = pvc_used_kib(pvc_path)
        print(f"\nPVC garage после удаления объектов замера: {mib_from_kib(current):.1f} МиБ "
              f"(до замера {mib_from_kib(initial):.1f} МиБ).", flush=True)
        if args.gc_wait:
            deadline = time.monotonic() + args.gc_wait
            lowest = current
            while time.monotonic() < deadline:
                time.sleep(min(30, max(0, deadline - time.monotonic())))
                lowest = min(lowest, pvc_used_kib(pvc_path))
            final = pvc_used_kib(pvc_path)
            print(f"После ожидания {args.gc_wait} с: {mib_from_kib(final):.1f} МиБ "
                  f"(минимум {mib_from_kib(lowest):.1f} МиБ, до замера {mib_from_kib(initial):.1f} МиБ).")
    finally:
        forward.terminate()
        try:
            forward.wait(timeout=5)
        except subprocess.TimeoutExpired:
            forward.kill()
        for path in workdir.glob("*"):
            path.unlink(missing_ok=True)
        workdir.rmdir()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", default=DEFAULT_SIZES,
                        help=f"размеры файлов в МиБ через запятую (по умолчанию {DEFAULT_SIZES})")
    parser.add_argument("--parallel", default=DEFAULT_PARALLEL,
                        help=f"число параллельных проверок через запятую (по умолчанию {DEFAULT_PARALLEL})")
    parser.add_argument("--gc-wait", type=int, default=0,
                        help="ожидание освобождения блоков Garage после удаления, секунд (0 — не ждать)")
    args = parser.parse_args()
    try:
        args.sizes = [int(value) for value in args.sizes.split(",") if value.strip()]
        args.parallel = [int(value) for value in args.parallel.split(",") if value.strip()]
        if not args.sizes or not args.parallel or min(args.sizes) < 1 or min(args.parallel) < 1:
            raise ValueError
    except ValueError:
        raise SystemExit("Ошибка: --sizes и --parallel ожидают положительные целые числа через запятую.")
    if args.gc_wait < 0:
        raise SystemExit("Ошибка: --gc-wait не может быть отрицательным.")
    if not KEY_FILE.exists():
        raise SystemExit("Ошибка: нет локального ключа S3. Выполните `just up <full|lite>`.")
    credential = json.loads(KEY_FILE.read_text())
    try:
        measure(credential, args)
    except Failure as error:
        raise SystemExit(f"Ошибка: {error}")


if __name__ == "__main__":
    main()
