#!/usr/bin/env python3
"""Run OpenCode with local SQLite and consistent backups on a data link.

Without a data link, everything stays on the Studio's own filesystem.
"""

import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import shlex
import socket
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time


# Used when OPENCODE_DATA_LINK is unset. It is on the Studio's own filesystem,
# so only Studio checkpoints keep it.
LOCAL_STORAGE = Path("/var/lib/opencode-studio/local")
CLI_ENV_FILE = Path("/run/opencode-studio.env")


def storage_root(env):
    raw = env.get("OPENCODE_DATA_LINK", "")
    local = env.get("OPENCODE_LOCAL_STORAGE") == "1"
    if not raw:
        LOCAL_STORAGE.mkdir(mode=0o700, parents=True, exist_ok=True)
        raw, local = str(LOCAL_STORAGE), True
    mount = Path(raw).resolve(strict=True)
    if not mount.is_dir():
        raise ValueError("OPENCODE_DATA_LINK must be a directory")
    if not local:
        if not mount.is_relative_to("/workspace/data"):
            raise ValueError("OPENCODE_DATA_LINK must be beneath /workspace/data")
        fs = subprocess.check_output(
            ["findmnt", "-T", str(mount), "-n", "-o", "FSTYPE"], text=True
        ).strip()
        if not fs.startswith("fuse"):
            raise ValueError("OPENCODE_DATA_LINK must be on a Fusion/FUSE mount")
    instance = env.get("OPENCODE_INSTANCE", "opencode")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", instance):
        raise ValueError("OPENCODE_INSTANCE must be a simple directory name")
    root = mount / instance
    root.mkdir(mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=root) as probe:
        probe.write(b"writable")
        probe.flush()
        os.fsync(probe.fileno())
    return root


def backup_database(database, destination):
    """Use SQLite's online backup API, including commits still in the WAL."""
    if not database.exists():
        return False
    with tempfile.TemporaryDirectory(dir=database.parent) as tmp:
        snapshot = Path(tmp) / "snapshot.db"
        deadline = time.monotonic() + 15

        def progress(*_):
            if time.monotonic() > deadline:
                raise TimeoutError("SQLite backup exceeded 15 seconds")

        with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as source:
            with sqlite3.connect(snapshot) as target:
                source.backup(target, pages=256, progress=progress, sleep=0.05)
                if target.execute("PRAGMA quick_check").fetchone() != ("ok",):
                    raise RuntimeError("SQLite backup failed its integrity check")
        destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, pending = tempfile.mkstemp(prefix=".snapshot-", dir=destination.parent)
        try:
            with os.fdopen(fd, "wb") as output, snapshot.open("rb") as source:
                shutil.copyfileobj(source, output)
                output.flush()
                os.fsync(output.fileno())
            os.replace(pending, destination)
        finally:
            Path(pending).unlink(missing_ok=True)
    return True


def prepare(env, root, runtime):
    data = runtime / "data" / "opencode"
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    database = data / "opencode.db"
    snapshot = root / "state" / "opencode.db"
    if not database.exists() and snapshot.exists():
        # Read the cloud object as bytes; SQLite must open only local files.
        pending = database.with_suffix(".restore")
        try:
            shutil.copyfile(snapshot, pending)
            with sqlite3.connect(pending) as source:
                if source.execute("PRAGMA quick_check").fetchone() != ("ok",):
                    raise RuntimeError(
                        "Saved OpenCode database failed its integrity check"
                    )
            os.replace(pending, database)
        finally:
            pending.unlink(missing_ok=True)
    config = root / "config" / "opencode"
    config.mkdir(mode=0o700, parents=True, exist_ok=True)
    config_file = config / "opencode.json"
    if not config_file.exists():
        shutil.copyfile(Path(__file__).with_name("opencode.json"), config_file)
    work = root / "work"
    work.mkdir(mode=0o700, exist_ok=True)
    env.update(
        {
            "XDG_DATA_HOME": str(runtime / "data"),
            "XDG_STATE_HOME": str(runtime / "state"),
            "XDG_CACHE_HOME": str(runtime / "cache"),
            "XDG_CONFIG_HOME": str(root / "config"),
            "OPENCODE_DB": str(database),
        }
    )
    # Add launch settings without modifying the user's persisted config.
    override = json.loads(env.get("OPENCODE_CONFIG_CONTENT", "{}"))
    if env.get("SEQERA_ACCESS_TOKEN"):
        servers = override.setdefault("mcp", {}).setdefault("servers", {})
        servers["seqera"] = {
            "type": "remote",
            "url": "https://mcp.seqera.io/mcp",
            "oauth": False,
            "headers": {"Authorization": "Bearer {env:SEQERA_ACCESS_TOKEN}"},
        }
    if env.get("OPENCODE_MODEL"):
        override["model"] = env["OPENCODE_MODEL"]
    env["OPENCODE_CONFIG_CONTENT"] = json.dumps(override)
    return database, snapshot, work


def write_cli_environment(env, path=CLI_ENV_FILE):
    """Make the same service and database configuration visible to SSH CLI calls."""
    keys = (
        "XDG_DATA_HOME",
        "XDG_STATE_HOME",
        "XDG_CACHE_HOME",
        "XDG_CONFIG_HOME",
        "OPENCODE_DB",
        "OPENCODE_CONFIG_CONTENT",
        "OPENCODE_SERVER_PASSWORD",
    )
    values = {key: env[key] for key in keys if env.get(key)}
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    fd, pending = tempfile.mkstemp(prefix=".opencode-studio-env-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as output:
            for key, value in values.items():
                output.write(f"export {key}={shlex.quote(value)}\n")
            output.flush()
            os.fsync(output.fileno())
        os.chmod(pending, 0o600)
        os.replace(pending, path)
    finally:
        Path(pending).unlink(missing_ok=True)


def service_command(arguments, env, cwd, timeout=180):
    """Run an OpenCode service command without leaking its output to Studio logs."""
    return subprocess.run(
        ["opencode", "service", *arguments],
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def service_is_running(result):
    """OpenCode service status prints its URL only while the daemon is running."""
    return result.returncode == 0 and "http://" in result.stdout.lower()


def service_port_is_open(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def service_api_is_ready(port):
    """Distinguish a listening socket from OpenCode's 503 startup response."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", "/api/info")
        return connection.getresponse().status in (200, 401)
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def configure_service(env, work, port):
    """Persist service settings so both studio.py and SSH login shells find it."""
    settings = [
        ("hostname", "0.0.0.0"),
        ("port", str(port)),
    ]
    for key, value in settings:
        result = service_command(["set", key, "--", value], env, work)
        if result.returncode:
            raise RuntimeError(f"OpenCode service could not configure {key}")
    service_env = (
        "XDG_DATA_HOME",
        "XDG_STATE_HOME",
        "XDG_CACHE_HOME",
        "XDG_CONFIG_HOME",
        "OPENCODE_DB",
        "OPENCODE_CONFIG_CONTENT",
        "SEQERA_ACCESS_TOKEN",
        "OPENCODE_MODEL",
    )
    for key in service_env:
        if env.get(key):
            result = service_command(["set", "env", key, "--", env[key]], env, work)
            if result.returncode:
                raise RuntimeError(f"OpenCode service could not configure {key}")
    password = env.get("OPENCODE_SERVER_PASSWORD")
    if password:
        result = service_command(["set", "password", "--", password], env, work)
        if result.returncode:
            raise RuntimeError("OpenCode service could not configure its password")


def start_service(env, work, port, timeout=600):
    configure_service(env, work, port)
    started = service_command(["start"], env, work, timeout=timeout)
    if started.returncode:
        # OpenCode 2.5 can exceed its own startup watchdog under amd64
        # emulation. It may leave the managed process running after returning
        # a timeout; keep supervising it instead of tearing it down.
        print(
            "OpenCode service start did not confirm readiness; checking its managed process",
            file=sys.stderr,
            flush=True,
        )
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            status = service_command(["status"], env, work, timeout=120)
        except subprocess.TimeoutExpired:
            status = subprocess.CompletedProcess(
                ["opencode", "service", "status"], 1, "", "status timed out"
            )
        if (
            service_is_running(status)
            and service_port_is_open(port)
            and service_api_is_ready(port)
        ):
            return
        time.sleep(10)
    raise RuntimeError("OpenCode background service did not become API-ready")


def stop_service(env, work):
    try:
        result = service_command(["stop"], env, work, timeout=120)
        if result.returncode:
            print("OpenCode service stop returned a failure", file=sys.stderr, flush=True)
    except (OSError, subprocess.TimeoutExpired):
        print("OpenCode service stop did not complete", file=sys.stderr, flush=True)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            status = service_command(["status"], env, work, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return
        if not service_is_running(status):
            return
        time.sleep(1)
    print("OpenCode service still reports running after stop", file=sys.stderr, flush=True)


def default_notices(env, root):
    """Say which defaults apply to unset inputs, and what each one costs."""
    notices = []
    if not (env.get("OPENCODE_SERVER_PASSWORD") or env.get("OPENCODE_PASSWORD")):
        notices.append(
            "OPENCODE_SERVER_PASSWORD is not set. OpenCode's background "
            "service generates and stores a password for Rune's SSH discovery."
        )
    if not env.get("OPENCODE_DATA_LINK"):
        notices.append(
            "OPENCODE_DATA_LINK is not set. Work files, config and database "
            f"backups are kept in {root} inside this Studio. Only Studio "
            "checkpoints keep them, in the compute environment's work "
            "directory: they return when this Studio is stopped and started, "
            "a Studio launched afresh starts empty, and nothing is written to "
            "a data link. Set OPENCODE_DATA_LINK to a writable data-link "
            "mount to keep them there."
        )
    return notices


def main():
    os.umask(0o077)
    env = os.environ.copy()
    port = int(env.get("CONNECT_TOOL_PORT", "3000"))
    interval = int(env.get("OPENCODE_BACKUP_INTERVAL", "60"))
    if not 1 <= port <= 65535 or interval < 5:
        raise ValueError("Use a valid port and a backup interval of at least 5 seconds")
    root = storage_root(env)
    for notice in default_notices(env, root):
        print(notice, flush=True)
    identity = hashlib.sha256(str(root).encode()).hexdigest()[:16]
    runtime = Path("/var/lib/opencode-studio") / f"{root.name}-{identity}"
    runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Same-host exclusion only. A separate Studio must use a separate instance.
    with (runtime / "writer.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(
                "Another OpenCode process is using this instance"
            ) from None
        database, snapshot, work = prepare(env, root, runtime)
        stop = False

        def request_stop(*_):
            nonlocal stop
            stop = True

        signal.signal(signal.SIGTERM, request_stop)
        signal.signal(signal.SIGINT, request_stop)
        write_cli_environment(env)
        next_backup = time.monotonic() + interval
        next_status_check = time.monotonic() + 60
        backup_failed = False
        service_failed = False
        try:
            start_service(env, work, port)
            while not stop:
                if time.monotonic() >= next_backup:
                    try:
                        if backup_database(database, snapshot):
                            print("OpenCode database backup saved", flush=True)
                    except Exception as error:
                        print(
                            f"OpenCode backup failed: {type(error).__name__}",
                            file=sys.stderr,
                            flush=True,
                        )
                    next_backup = time.monotonic() + interval
                if time.monotonic() >= next_status_check:
                    try:
                        status = service_command(["status"], env, work, timeout=60)
                    except subprocess.TimeoutExpired:
                        status = subprocess.CompletedProcess(
                            ["opencode", "service", "status"], 1, "", "status timed out"
                        )
                    if not service_is_running(status):
                        print("OpenCode background service stopped unexpectedly", file=sys.stderr, flush=True)
                        service_failed = True
                        break
                    next_status_check = time.monotonic() + 60
                time.sleep(0.2)
        finally:
            try:
                stop_service(env, work)
            except Exception as error:
                print(
                    f"OpenCode service cleanup failed: {type(error).__name__}",
                    file=sys.stderr,
                    flush=True,
                )
            try:
                if backup_database(database, snapshot):
                    print("Final OpenCode database backup saved", flush=True)
            except Exception as error:
                print(
                    f"Final OpenCode backup failed: {type(error).__name__}",
                    file=sys.stderr,
                    flush=True,
                )
                backup_failed = True
        return 1 if backup_failed or service_failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, RuntimeError, OSError) as error:
        print(f"OpenCode Studio startup failed: {error}", file=sys.stderr)
        sys.exit(1)
