"""Build and preview generated applications in Docker, separately from the API."""

import base64
import hashlib
from urllib.parse import quote, urlsplit
import os
import subprocess
import tempfile
import time
from pathlib import Path

import httpx


def source_path(name):
    name = name.replace("\\", "/")
    parts = name.split("/")
    if any(
        not part or part in (".", "..") or ":" in part or "\x00" in part
        for part in parts
    ):
        raise ValueError("Invalid generated source path")
    if any(part.lower() in (".git", "node_modules", ".venv") for part in parts):
        raise ValueError("Generated dependencies cannot be part of the source archive")
    return name


def docker(*args, timeout=60):
    try:
        proc = subprocess.run(
            ["docker", *args],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("Docker runner unavailable: install Docker CLI on the API worker") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Docker {args[0]} timed out after {timeout}s on the API worker") from exc
    if proc.returncode:
        if any(marker in proc.stderr.lower() for marker in (
            "docker_engine", "dockerdesktoplinuxengine", "docker.sock",
            "cannot connect to the docker daemon", "failed to connect to the docker api",
        )):
            raise RuntimeError("Docker runner unavailable: start the Docker engine on the API worker and retry validation")
        detail = proc.stderr or proc.stdout or "Docker runner failed"
        # Buildx may append several KB of Go stack traces after the actual error.
        if args[0] == "build":
            end = detail.rfind("ERROR: failed to build")
            if end >= 0:
                detail = detail[:end] + detail[end:].splitlines()[0]
        raise RuntimeError(detail[-3500:])
    return proc.stdout.strip()


def remote(operation, pid, **payload):
    url = os.environ["DEVFORGE_RUNNER_URL"].rstrip("/")
    parts = urlsplit(url)
    token = os.getenv("DEVFORGE_RUNNER_TOKEN", "")
    if len(token) < 32 or not parts.hostname or not (
        parts.scheme == "https" or
        (parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1"))
    ):
        raise RuntimeError("Docker runner unavailable: check runner URL and token")
    try:
        response = httpx.post(
            url + "/execute/" + operation, json={"pid": pid, **payload},
            headers={"Authorization": "Bearer " + token}, trust_env=False,
            timeout=7 if operation == "available" else httpx.Timeout(int(os.getenv("RUNNER_BUILD_TIMEOUT", "300")) + 180, connect=8),
        )
        if response.status_code == 409:
            raise RuntimeError(response.json()["detail"])
        response.raise_for_status()
        return response.json()["result"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("Docker runner unavailable: check worker connectivity and credentials") from exc


def available(pid="health"):
    try:
        if os.getenv("DEVFORGE_RUNNER_URL"):
            return remote("available", pid) is True
        return bool(docker("version", "--format", "{{.Server.Version}}", timeout=5))
    except RuntimeError:
        return False


def logs(pid):
    if os.getenv("DEVFORGE_RUNNER_URL"):
        return remote("logs", pid)
    return docker("logs", "--tail", "500", resource(pid))


def preview(pid, method, path, headers, params, body):
    if os.getenv("DEVFORGE_RUNNER_URL"):
        return remote("preview", pid, method=method, path=path, headers=headers, params=params, body=body)
    runtime = inspect(pid)
    if not runtime["running"]:
        raise RuntimeError("Preview is stopped")
    response = httpx.request(
        method, f"http://127.0.0.1:{runtime['port']}/" + quote(path, safe="/"),
        content=base64.b64decode(body), headers=headers, params=params,
        timeout=15, trust_env=False,
    )
    return {"location": response.headers.get("location", ""), "status": response.status_code, "mime": response.headers.get("content-type", "application/octet-stream"),
            "body": base64.b64encode(response.content).decode()}


def resource(pid):
    return "devforge-" + hashlib.sha256(pid.encode()).hexdigest()[:32]


def build(pid, files):
    if os.getenv("DEVFORGE_RUNNER_URL"):
        return remote("build", pid, files=files)
    if not any(f["path"] == "Dockerfile" for f in files):
        raise RuntimeError(
            "A root Dockerfile is required for isolated build verification"
        )
    with tempfile.TemporaryDirectory() as root:
        for f in files:
            dest = Path(root) / source_path(f["path"])
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(f["content"].encode())
        docker(
            "build",
            "-t",
            resource(pid),
            root,
            timeout=int(os.getenv("RUNNER_BUILD_TIMEOUT", "300")),
        )


def stop(pid):
    if os.getenv("DEVFORGE_RUNNER_URL"):
        return remote("stop", pid)
    try:
        docker("rm", "-f", resource(pid))
    except RuntimeError as exc:
        if "No such container" not in str(exc):
            raise


def inspect(pid):
    if os.getenv("DEVFORGE_RUNNER_URL"):
        try:
            return remote("inspect", pid)
        except RuntimeError:
            return {"running": False, "state": "unavailable"}
    try:
        value = docker(
            "inspect",
            "--type",
            "container",
            "--format",
            '{{.State.Running}} {{(index (index .NetworkSettings.Ports "8080/tcp") 0).HostPort}}',
            resource(pid),
        )
        running, port = value.split()
        if running == "true":
            return {"running": True, "state": "running", "port": int(port)}
    except (RuntimeError, ValueError):
        pass
    return {"running": False, "state": "stopped"}


def start(pid):
    if os.getenv("DEVFORGE_RUNNER_URL"):
        return remote("start", pid)
    current = inspect(pid)
    if current["running"]:
        return current
    stop(pid)
    name = resource(pid)
    docker(
        "run",
        "-d",
        "--name",
        name,
        "--memory",
        "512m",
        "--cpus",
        "1",
        "--pids-limit",
        "128",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "-e",
        "PORT=8080",
        "-p",
        "127.0.0.1::8080",
        name,
    )
    try:
        for _ in range(45):
            current = inspect(pid)
            if current["running"]:
                try:
                    response = httpx.get(
                        f"http://127.0.0.1:{current['port']}/",
                        timeout=2,
                        trust_env=False,
                    )
                    if response.is_success:
                        return current
                except httpx.HTTPError:
                    pass
            time.sleep(1)
        raise RuntimeError(
            "Generated application did not return a successful response on port 8080"
        )
    except BaseException:
        stop(pid)
        raise


def restart(pid):
    if os.getenv("DEVFORGE_RUNNER_URL"):
        return remote("restart", pid)
    stop(pid)
    return start(pid)


def test_command(pid, command):
    """Run the project's test command in a disposable copy of the built image."""
    if os.getenv("DEVFORGE_RUNNER_URL"):
        return remote("test_command", pid, command=command)
    if not isinstance(command, list) or not command or not all(
        isinstance(arg, str) and arg and "\x00" not in arg for arg in command
    ):
        raise ValueError("devforge.tests.json commands must be nonempty arrays of strings")
    name = resource(pid) + "-tests"
    try:
        docker(
            "run", "--rm", "--name", name, "--network", "none",
            "--memory", "512m", "--cpus", "1", "--pids-limit", "128",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--entrypoint", command[0], resource(pid), *command[1:], timeout=120,
        )
    finally:
        try:
            docker("rm", "-f", name)
        except RuntimeError:
            pass
