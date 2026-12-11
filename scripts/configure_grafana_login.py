"""Verify an existing Grafana login and write its SOPS-encrypted Kubernetes Secret."""

import argparse
import base64
import getpass
import json
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward an Authorization header to a redirected destination.
        return None


def verify_login(username: str, password: str, context: str) -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    command = [
        "kubectl",
        "--context",
        context,
        "--request-timeout=10s",
        "-n",
        "monitoring",
        "port-forward",
        "service/grafana",
        f"{port}:3000",
        "--address=127.0.0.1",
    ]
    tunnel = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    base = f"http://127.0.0.1:{port}/lab/grafana/api"
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if tunnel.poll() is not None:
                raise SystemExit(
                    "Port forwarding failed. Check kubectl access/context. Nothing written."
                )
            try:
                with opener.open(base + "/health", timeout=2) as response:
                    if json.load(response).get("database") == "ok":
                        break
            except (OSError, ValueError):
                pass
            time.sleep(0.2)
        else:
            raise SystemExit("Grafana did not become reachable. Nothing written.")

        auth = base64.b64encode(f"{username}:{password}".encode()).decode()
        request = urllib.request.Request(
            base + "/admin/stats", headers={"Authorization": "Basic " + auth}
        )
        try:
            with opener.open(request, timeout=10) as response:
                stats = json.load(response)
                if not isinstance(stats, dict) or "users" not in stats:
                    raise SystemExit("Unexpected Grafana response. Nothing written.")
        except urllib.error.HTTPError as error:
            if error.code in (401, 403):
                raise SystemExit(
                    "Grafana rejected the login or server-admin permission. Nothing written."
                ) from None
            raise SystemExit("Grafana verification failed. Nothing written.") from None
    finally:
        tunnel.terminate()
        try:
            tunnel.wait(timeout=5)
        except subprocess.TimeoutExpired:
            tunnel.kill()
            tunnel.wait()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", default="default")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    relative = Path("clusters/home/infra/controllers/monitoring/grafana-admin-secret.yaml")
    target = repo / relative
    if not sys.stdin.isatty():
        parser.exit(2, "Run this interactively for a hidden password prompt.\n")
    if target.exists():
        parser.exit(2, "Encrypted credential file already exists; refusing to overwrite it.\n")
    if not (repo / ".sops.yaml").is_file():
        parser.exit(2, "Missing GitOps SOPS configuration. Nothing written.\n")

    username = input("Existing Grafana server-admin username [admin]: ").strip() or "admin"
    password = getpass.getpass("Existing working password (hidden input): ")
    if ":" in username or not password:
        parser.exit(2, "A valid username and nonempty password are required.\n")
    try:
        verify_login(username, password, args.context)
        secret = {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {"name": "grafana-admin", "namespace": "monitoring"},
            "type": "Opaque",
            "data": {
                "admin-user": base64.b64encode(username.encode()).decode(),
                "admin-password": base64.b64encode(password.encode()).decode(),
            },
        }
        result = subprocess.run(
            [
                "sops",
                "--encrypt",
                "--input-type",
                "json",
                "--output-type",
                "json",
                "--filename-override",
                str(relative),
                "/dev/stdin",
            ],
            input=json.dumps(secret),
            capture_output=True,
            text=True,
            cwd=repo,
            timeout=30,
            check=False,
        )
        if result.returncode != 0:
            parser.exit(1, "SOPS encryption failed. Nothing written.\n")
        encrypted = json.loads(result.stdout)
        if (
            "sops" not in encrypted
            or set(encrypted.get("data", {})) != {"admin-user", "admin-password"}
            or not all(value.startswith("ENC[AES256_GCM,") for value in encrypted["data"].values())
        ):
            parser.exit(1, "SOPS ciphertext validation failed. Nothing written.\n")
        # JSON is valid YAML. Only SOPS ciphertext reaches the filesystem.
        with target.open("x") as destination:
            destination.write(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        parser.exit(1, "Credential setup failed. No plaintext credential was written.\n")
    print(f"Verified existing login; encrypted credential written to {target}")
    print("Your Grafana password is unchanged. The Secret has not been applied or committed.")


if __name__ == "__main__":
    main()
