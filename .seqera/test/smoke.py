#!/usr/bin/env python3
"""Exercise the background service, its tool-port alias, auth, and recovery."""

import base64
import http.client
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

image = sys.argv[1] if len(sys.argv) > 1 else "opencode-studio"
identity = "opencode-smoke-" + uuid.uuid4().hex[:12]
volume = identity + "-data"
password = secrets.token_urlsafe(32)
environment = {**os.environ, "OPENCODE_SERVER_PASSWORD": password}
work = "/local-data/opencode/work"
containers = []
configured = (
    "--mount",
    f"source={volume},target=/local-data",
    "-e",
    "OPENCODE_SERVER_PASSWORD",
    "-e",
    "OPENCODE_LOCAL_STORAGE=1",
    "-e",
    "OPENCODE_DATA_LINK=/local-data",
    "-e",
    "OPENCODE_BACKUP_INTERVAL=5",
)


def basic(secret):
    return "Basic " + base64.b64encode(f"opencode:{secret}".encode()).decode()


authorization = basic(password)


def docker(*args):
    return subprocess.check_output(
        ["docker", *args], text=True, env=environment
    ).strip()


def start(suffix, settings=configured):
    name = identity + suffix
    docker(
        "run",
        "-d",
        "--platform=linux/amd64",
        "--name",
        name,
        "-p",
        "127.0.0.1::3000",
        "--stop-timeout",
        "90",
        *settings,
        "--entrypoint",
        "python3",
        image,
        "/app/studio.py",
    )
    containers.append(name)
    address = docker("port", name, "3000/tcp")
    base = "http://" + address
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        try:
            request(base, "/api/info")
            return name, base
        except urllib.error.HTTPError as error:
            if error.code == 401:
                # The unset-password case has a generated secret, so the
                # configured smoke password cannot authenticate this probe.
                return name, base
            if error.code != 503:
                raise
        except (urllib.error.URLError, http.client.HTTPException, OSError):
            time.sleep(0.5)
    raise RuntimeError("OpenCode tool API did not start within 600 seconds")


def request(base, path, body=None, auth=True, decode=True):
    headers = {"Authorization": authorization if auth is True else auth} if auth else {}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=45) as response:
        raw = response.read()
        return json.loads(raw) if decode else raw


def service_request(container, base, path):
    script = (
        "import json,sys,urllib.request; "
        "req=urllib.request.Request(sys.argv[1]+sys.argv[2],"
        "headers={'Authorization':sys.argv[3]}); "
        "print(urllib.request.urlopen(req,timeout=15).read().decode())"
    )
    return json.loads(
        docker("exec", container, "python3", "-c", script, base, path, authorization)
    )


def service_status(container):
    return docker("exec", container, "opencode", "service", "status")


try:
    docker("volume", "create", volume)
    first, tool_base = start("-first")
    status_url = service_status(first).splitlines()[-1]
    assert status_url.startswith("http://"), status_url
    assert urllib.parse.urlparse(status_url).port == 3000, status_url
    service_password = docker("exec", first, "opencode", "service", "get", "password")
    assert service_password == password, "Service registration password differs"
    service_env = json.loads(docker("exec", first, "opencode", "service", "get", "env"))
    db_path = service_env["OPENCODE_DB"]
    docker("exec", first, "test", "-f", db_path)
    try:
        request(tool_base, "/api/info", auth=False)
        raise AssertionError("Tool port accepted unauthenticated access")
    except urllib.error.HTTPError as error:
        assert error.code == 401, error.code
    tool_info = request(tool_base, "/api/info")
    service_info = service_request(first, status_url, "/api/info")
    assert tool_info["version"] == service_info["version"]
    page = request(tool_base, "/", auth=False, decode=False)
    assert b"<html" in page.lower(), "Web UI HTML was not served"
    created = request(
        tool_base,
        "/api/session",
        {"title": "OpenCode service proof", "location": {"directory": work}},
    )
    session_id = created["data"]["id"]
    service_session = service_request(first, status_url, "/api/session/" + session_id)
    assert service_session["data"]["id"] == session_id, (
        "Service URL does not see the session created through Connect tool port"
    )
    query = urllib.parse.urlencode({"location[directory]": work})
    mcp = request(tool_base, "/api/mcp?" + query)
    seqera = next(
        (server for server in mcp["data"] if server["name"] == "seqera"), None
    )
    deadline = time.monotonic() + 50
    while (
        seqera is None or seqera["status"]["status"] == "pending"
    ) and time.monotonic() < deadline:
        time.sleep(0.5)
        mcp = request(tool_base, "/api/mcp?" + query)
        seqera = next(
            (server for server in mcp["data"] if server["name"] == "seqera"), None
        )
    assert seqera is not None, "Seqera MCP was not registered within 50 seconds"
    mcp_status = seqera["status"]["status"]
    assert mcp_status in ("needs_auth", "connected"), seqera["status"]
    docker(
        "exec",
        first,
        "python3",
        "-c",
        "from pathlib import Path; Path('/local-data/opencode/work/demo.txt').write_text('hello from OpenCode')",
    )
    docker("stop", first)
    logs = docker("logs", first)
    assert password not in logs, "Web password appeared in container logs"
    assert "Final OpenCode database backup saved" in logs, (
        "No final backup was confirmed"
    )
    assert docker("inspect", "--format", "{{.State.ExitCode}}", first) == "0"
    docker("rm", first)
    containers.remove(first)
    second, restored_tool_base = start("-restored")
    restored = request(restored_tool_base, "/api/session/" + session_id)
    assert restored["data"]["title"] == "OpenCode service proof"
    marker = docker("exec", second, "cat", work + "/demo.txt")
    assert marker == "hello from OpenCode"
    # The service generates and persists a password when none is configured.
    unset, unset_tool_base = start("-unset", ())
    generated_password = docker(
        "exec", unset, "opencode", "service", "get", "password"
    )
    assert generated_password, "Service did not generate a discovery password"
    try:
        request(unset_tool_base, "/api/info", auth=False)
        raise AssertionError("Unauthenticated API access was accepted")
    except urllib.error.HTTPError as error:
        assert error.code == 401, error.code
    request(unset_tool_base, "/api/info", auth=basic(generated_password))
    assert docker("inspect", "--format", "{{.State.Running}}", unset) == "true"
    report = {
        "service_status": status_url,
        "service_and_tool_port_same_session": True,
        "api_auth": "passed",
        "server_password_logs": "absent",
        "seqera_mcp_status": mcp_status,
        "session_restored": True,
        "work_file_restored": True,
        "generated_service_password": "available through service get password",
        "real_model_turn": "not run",
        "live_fusion": "not tested",
    }
    print(json.dumps(report, indent=2))
except Exception:
    for name in containers:
        logs = subprocess.run(["docker", "logs", name], capture_output=True, text=True)
        safe = (logs.stdout + logs.stderr).replace(password, "<test-password>")
        safe = safe.replace(authorization, "<test-authorization>")
        print(safe[-3000:], file=sys.stderr)
    raise
finally:
    for name in containers:
        subprocess.run(["docker", "stop", name], capture_output=True, check=False)
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)
    subprocess.run(["docker", "volume", "rm", volume], capture_output=True, check=False)
