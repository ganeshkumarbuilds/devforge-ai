"""Build and preview generated applications in Docker, separately from the API."""

import hashlib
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


def resource(pid):
    return "devforge-" + hashlib.sha256(pid.encode()).hexdigest()[:32]


def build(pid, files):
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
    try:
        docker("rm", "-f", resource(pid))
    except RuntimeError as exc:
        if "No such container" not in str(exc):
            raise


def inspect(pid):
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
    stop(pid)
    return start(pid)


def test_command(pid, command):
    """Run the project's test command in a disposable copy of the built image."""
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
