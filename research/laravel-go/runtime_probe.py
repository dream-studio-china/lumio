"""Exercise the pinned Laravel Go starter's real HTTP kernel and middleware.

The script verifies the pinned starter archive, copies a test-only fixture into
a disposable extraction, builds it with the verified temporary Go toolchain
already on PATH, and probes one loopback-only route. It never installs a route
in the repository, opens a database, or contacts an external service.

Build and server environments are explicit allowlists. Build caches and HOME
live inside the disposable tree; the server receives only synthetic values.
Captures are written with mode 0600 and deleted with the temporary tree.

The response and both capture streams are inspected after the server has
stopped. Failure markers must be absent after the test-only redacting log
handler has run, which also proves that the marker was present in the raw
record. A separate control shows that the framework's default logger records
the known failure markers but no bearer or cookie markers. Raw captures and
raw boot/build errors are never printed.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time

REVISION = "c1de98e0c183109697b4be41db58730b1b06f450"
STARTER_SHA256 = "c73c3c70b243b4bd91997bdd4f6843f945fda2121398f9551c57a55c791e3f74"
GO_VERSION = "go1.27.5"

PROBE_PATH = "/__runtime/probe"
FIXED_ACTION = "submission.edit"
FIXED_REALM = "channel"
FIXED_TARGET = "submission-runtime-a"

VALID_TOKEN = "synthetic-runtime-valid-bearer-v1"
VIEWER_TOKEN = "synthetic-runtime-viewer-bearer-v1"
WRONG_REALM_TOKEN = "synthetic-runtime-wrong-realm-bearer-v1"
FORGED_TOKEN = "synthetic-runtime-forged-bearer-v1"
MISSING_MEMBERSHIP_TOKEN = "synthetic-runtime-missing-membership-bearer-v1"
TARGET_MISMATCH_TOKEN = "synthetic-runtime-target-mismatch-bearer-v1"
CHANNEL_MISMATCH_TOKEN = "synthetic-runtime-channel-mismatch-bearer-v1"
INACTIVE_CHANNEL_TOKEN = "synthetic-runtime-inactive-channel-bearer-v1"
NONEDITABLE_TOKEN = "synthetic-runtime-noneditable-bearer-v1"
WRONG_AUTHOR_TOKEN = "synthetic-runtime-wrong-author-bearer-v1"
UNAVAILABLE_TOKEN = "synthetic-runtime-authority-down-bearer-v1"
COOKIE_SECRET = "synthetic-runtime-cookie-secret-v1"
REQUEST_SECRET = "synthetic-runtime-request-secret-v1"
AUTHORITY_SECRET = "synthetic-runtime-authority-secret-v1"
INJECTED_SECRET = "synthetic-runtime-injected-secret-v1"
PANIC_SECRET = "synthetic-runtime-panic-secret-v1"

ALL_MARKERS = [
    ("valid bearer", VALID_TOKEN),
    ("viewer bearer", VIEWER_TOKEN),
    ("wrong-realm bearer", WRONG_REALM_TOKEN),
    ("forged bearer", FORGED_TOKEN),
    ("missing-membership bearer", MISSING_MEMBERSHIP_TOKEN),
    ("target-mismatch bearer", TARGET_MISMATCH_TOKEN),
    ("channel-mismatch bearer", CHANNEL_MISMATCH_TOKEN),
    ("inactive-channel bearer", INACTIVE_CHANNEL_TOKEN),
    ("noneditable-target bearer", NONEDITABLE_TOKEN),
    ("wrong-author bearer", WRONG_AUTHOR_TOKEN),
    ("unavailable-authority bearer", UNAVAILABLE_TOKEN),
    ("cookie", COOKIE_SECRET),
    ("request", REQUEST_SECRET),
    ("authority error", AUTHORITY_SECRET),
    ("injected error", INJECTED_SECRET),
    ("panic", PANIC_SECRET),
]

FIXTURE = Path(__file__).resolve().with_name("runtime-fixture")
STANDARD_PATH = ["/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]

_children: set[subprocess.Popen] = set()
_children_lock = threading.Lock()


class ProbeError(RuntimeError):
    pass


class ProbeInterrupted(ProbeError):
    def __init__(self, signum: int):
        super().__init__(f"received signal {signum}")
        self.signum = signum


def redact_for_report(text: str) -> str:
    for _, marker in ALL_MARKERS:
        text = text.replace(marker, "[redacted]")
    return text


def fail(message: str) -> None:
    raise ProbeError(redact_for_report(message))


def require(condition: bool, message: str) -> None:
    if not condition:
        fail(message)


def check_fixture() -> None:
    require(
        not any(FIXTURE.rglob("*.go")),
        "runtime fixture contains a discoverable .go file; use the .go.tmpl suffix",
    )
    source = (FIXTURE / "runtimeprobe" / "runtimeprobe.go.tmpl").read_text()
    for label, marker in ALL_MARKERS:
        require(marker in source, f"fixture source does not define the synthetic {label} marker")
        for other_label, other in ALL_MARKERS:
            if other_label != label:
                require(marker not in other, "synthetic markers overlap")
    for required in ("Render", "Respond", "RedactLogs", "Register"):
        require(required in source, f"fixture source does not define {required}")


def overlay_fixture(app: Path) -> None:
    # Keep the fixture out of normal Go package discovery in the repository.
    # The disposable starter copy receives ordinary .go files.
    shutil.copytree(FIXTURE, app, dirs_exist_ok=True)
    templates = sorted(app.rglob("*.go.tmpl"))
    require(templates, "runtime fixture has no Go templates")
    for template in templates:
        target = template.with_suffix("")
        target.write_bytes(template.read_bytes())
        template.unlink()


def _mkdir(path: Path) -> Path:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def _base_env(home: Path, tmp: Path) -> dict[str, str]:
    _mkdir(home)
    _mkdir(tmp)
    return {
        "PATH": os.pathsep.join(STANDARD_PATH),
        "HOME": str(home),
        "TMPDIR": str(tmp),
        "TMP": str(tmp),
        "TEMP": str(tmp),
        "LANG": "C",
        "LC_ALL": "C",
        "TZ": "UTC",
    }


def build_env(root: Path) -> dict[str, str]:
    go = shutil.which("go")
    require(go is not None, "the verified temporary Go toolchain is not on PATH")
    go_bin = Path(go).resolve().parent
    env = _base_env(_mkdir(root / "build-home"), _mkdir(root / "build-tmp"))
    env["PATH"] = os.pathsep.join(dict.fromkeys([str(go_bin), *STANDARD_PATH]))
    env.update({
        "GOENV": "off",
        "GOTOOLCHAIN": "local",
        "GOWORK": "off",
        "GOFLAGS": "-mod=readonly",
        "GO111MODULE": "on",
        "CGO_ENABLED": "0",
        "GOPROXY": "https://proxy.golang.org,direct",
        "GOSUMDB": "sum.golang.org",
        "GOTELEMETRY": "off",
        "GOPATH": str(_mkdir(root / "build-gopath")),
        "GOMODCACHE": str(_mkdir(root / "build-gomodcache")),
        "GOCACHE": str(_mkdir(root / "build-gocache")),
        "GOTMPDIR": str(_mkdir(root / "build-tmp")),
    })
    return env


def server_env(root: Path, port: int) -> dict[str, str]:
    env = _base_env(_mkdir(root / "server-home"), _mkdir(root / "server-tmp"))
    env.update({
        "APP_ENV": "testing",
        "APP_URL": f"http://127.0.0.1:{port}",
        "APP_KEY": "base64:" + base64.b64encode(secrets.token_bytes(32)).decode(),
        "APP_DEBUG": "false",
        "SESSION_DRIVER": "memory",
        "CACHE_STORE": "memory",
        "WORKFLOW_STORE": "memory",
        "FEATURE_STORE": "memory",
        "BROADCAST_CONNECTION": "discard",
        "QUEUE_CONNECTION": "sync",
        "INERTIA_SSR": "false",
        "OTEL_SDK_DISABLED": "true",
        "DATABASE_URL": "postgres://probe@127.0.0.1:1/probe?sslmode=disable",
        "LOG_CHANNEL": "stderr",
        "LOG_FORMAT": "json",
        "LOG_LEVEL": "debug",
    })
    return env


def _register_child(process: subprocess.Popen) -> None:
    # Every registered child starts a new session, so its process group id is
    # its leader pid. Remember it because the leader may exit before its
    # descendants do.
    setattr(process, "_probe_pgid", process.pid)
    with _children_lock:
        _children.add(process)


def _unregister_child(process: subprocess.Popen) -> None:
    with _children_lock:
        _children.discard(process)


def _group_exists(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _group_has_live_processes(pgid: int) -> bool:
    # A killed orphan can remain a zombie under an init that does not reap it.
    # Only live members matter for cleanup.
    try:
        entries = os.listdir("/proc")
    except OSError:
        if not _group_exists(pgid):
            return False
        try:
            listing = subprocess.run(
                ["ps", "-o", "pid=,stat=,pgid=", "-ax"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            for line in listing.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 3 and int(parts[2]) == pgid and not parts[1].startswith("Z"):
                    return True
            return False
        except (OSError, subprocess.SubprocessError, ValueError):
            return _group_exists(pgid)
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            stat = Path(f"/proc/{entry}/stat").read_text(errors="replace")
            rest = stat.rsplit(")", 1)[1].split()
            if int(rest[2]) == pgid and rest[0] != "Z":
                return True
        except (OSError, IndexError, ValueError):
            continue
    return False


def _signal_group(pgid: int, signum: int) -> None:
    try:
        # Only the recorded new session's group; never a broad process search.
        os.killpg(pgid, signum)
    except (ProcessLookupError, PermissionError):
        pass


def _wait_group_gone(pgid: int, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _group_has_live_processes(pgid):
            return True
        time.sleep(0.05)
    return not _group_has_live_processes(pgid)


def _reap(process: subprocess.Popen) -> None:
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass


def _stop_process(process: subprocess.Popen) -> None:
    pgid = int(getattr(process, "_probe_pgid", process.pid))
    # The leader may already have exited; descendants in its session can still
    # be running. Signal and reap the recorded group in both cases.
    _signal_group(pgid, signal.SIGTERM)
    if not _wait_group_gone(pgid, 5):
        _signal_group(pgid, signal.SIGKILL)
        _wait_group_gone(pgid, 2)
    _reap(process)


def stop_registered_children() -> None:
    with _children_lock:
        processes = list(_children)
    for process in processes:
        try:
            _stop_process(process)
        finally:
            _unregister_child(process)


def process_self_check() -> None:
    # Register immediately, even though the leader exits immediately. Cleanup
    # must still reach the child left in the leader's new session.
    leader = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import subprocess, sys; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])",
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    pgid = leader.pid
    _register_child(leader)
    try:
        leader.wait(timeout=5)
        require(_group_has_live_processes(pgid), "synthetic child did not survive its leader")
    finally:
        try:
            _stop_process(leader)
        finally:
            _unregister_child(leader)
    require(not _group_has_live_processes(pgid), "synthetic child group survived cleanup")
    print("PASS process self-check: lingering child group cleaned after leader exit")


def run_command_self_checks(root: Path) -> None:
    env = _base_env(_mkdir(root / "selfcheck-home"), _mkdir(root / "selfcheck-tmp"))

    def leader_code(exit_code: int, hold: bool) -> str:
        lines = [
            "import os, subprocess, sys, time",
            "with open(sys.argv[1], 'w') as pidfile:",
            "    pidfile.write(str(os.getpid()))",
            "subprocess.Popen([sys.executable, '-c', 'import os,time; os.close(1); os.close(2); time.sleep(60)'])",
        ]
        if hold:
            lines.append("time.sleep(60)")
        lines.append(f"sys.exit({exit_code})")
        return "\n".join(lines)

    def run_case(name: str, exit_code: int, hold: bool, expect_failure: bool) -> None:
        pidfile = root / f"run-{name}.pid"
        args = [sys.executable, "-c", leader_code(exit_code, hold), str(pidfile)]
        failed = False
        try:
            run_command(args, root, env, 10)
        except ProbeError as exc:
            failed = True
            if expect_failure:
                require("exited with status 3" in str(exc), f"{name} failed for the wrong reason")
        require(failed == expect_failure, f"{name} command had the wrong exit behavior")
        require(pidfile.exists(), f"{name} leader did not report its pid")
        pgid = int(pidfile.read_text())
        require(not _group_has_live_processes(pgid), f"{name} lingering descendant survived")

    run_case("normal", 0, False, False)
    run_case("nonzero", 3, False, True)

    pidfile = root / "run-interrupted.pid"
    args = [sys.executable, "-c", leader_code(0, True), str(pidfile)]
    timer = threading.Timer(0.5, lambda: os.kill(os.getpid(), signal.SIGTERM))
    timer.start()
    try:
        try:
            run_command(args, root, env, 10)
            fail("interruption self-check did not interrupt")
        except ProbeInterrupted:
            pass
    finally:
        timer.cancel()
    require(pidfile.exists(), "interrupted leader did not report its pid")
    pgid = int(pidfile.read_text())
    require(not _group_has_live_processes(pgid), "interrupted lingering descendant survived")
    print("PASS run_command self-check: normal, nonzero and interrupted lingering leaders cleaned")


def install_signal_handlers() -> None:
    def interrupted(signum: int, _frame) -> None:
        raise ProbeInterrupted(signum)

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)


def disable_signal_handlers() -> None:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    signal.signal(signal.SIGINT, signal.SIG_IGN)


def run_command(args: list[str], cwd: Path, env: dict[str, str], timeout: int) -> bytes:
    try:
        process = subprocess.Popen(
            args,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except OSError:
        fail(f"{args[0]} could not start")
    _register_child(process)
    try:
        try:
            stdout, _ = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            fail(f"{args[0]} timed out")
        require(process.returncode == 0, f"{args[0]} exited with status {process.returncode}")
        return stdout
    finally:
        try:
            _stop_process(process)
        finally:
            _unregister_child(process)


def build(app: Path, binary: Path, root: Path) -> None:
    env = build_env(root)
    version = run_command(["go", "env", "GOVERSION"], app, env, 30).decode("utf-8", "replace").strip()
    require(version == GO_VERSION, f"Go GOVERSION is not the verified {GO_VERSION}")
    run_command(["go", "mod", "download"], app, env, 600)
    run_command(["go", "mod", "verify"], app, env, 120)
    formatted = run_command(
        ["gofmt", "-l", "bootstrap/app.go", "routes/web.go", "runtimeprobe/runtimeprobe.go"],
        app,
        env,
        60,
    ).decode("utf-8", "replace")
    require(formatted.strip() == "", "fixture files are not gofmt-clean")
    run_command(["go", "vet", "./..."], app, env, 300)
    run_command(["go", "build", "-mod=readonly", "-o", str(binary), "."], app, env, 300)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class Response:
    def __init__(self, status: int, headers: list[tuple[str, str]], body: bytes):
        self.status = status
        self.headers = headers
        self.body = body
        self.header_map = {name.lower(): value for name, value in headers}

    def header(self, name: str) -> str:
        return self.header_map.get(name.lower(), "")

    def text(self) -> str:
        return self.body.decode("utf-8", "replace")

    def observed(self) -> str:
        headers = "\n".join(f"{name}: {value}" for name, value in self.headers)
        return f"{headers}\n{self.text()}"


def call(port: int, token: str | None, failure: str | None = None) -> Response:
    headers = {
        "Accept": "application/json",
        "Cookie": f"probe_cookie={COOKIE_SECRET}",
        "X-Synthetic-Request": REQUEST_SECRET,
        # These forged request fields must never replace the fixed action,
        # realm, target, principal or role.
        "X-Action": "catalog.list",
        "X-Realm": "service",
        "X-Target": "submission-forged-target",
        "X-Role": "owner",
        "X-Principal-ID": "forged-principal",
        "X-Policy-Version": "synthetic-request-policy-v1",
    }
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    if failure is not None:
        headers["X-Probe-Failure"] = failure

    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        connection.request("GET", PROBE_PATH, headers=headers)
        response = connection.getresponse()
        body = response.read(2_000_000)
        return Response(response.status, response.getheaders(), body)
    finally:
        connection.close()


def read_capture(path: Path) -> str:
    try:
        return path.read_text(errors="replace")
    except FileNotFoundError:
        return ""


def marker_labels(text: str) -> list[str]:
    return [label for label, marker in ALL_MARKERS if marker in text]


def captures_clean(stdout: str, stderr: str) -> bool:
    return not marker_labels(stdout) and not marker_labels(stderr)


def require_captures_clean(stdout: str, stderr: str, context: str) -> None:
    labels = sorted(set(marker_labels(stdout) + marker_labels(stderr)))
    require(not labels, f"{context} captures exposed synthetic markers: {', '.join(labels)}")


def capture_self_checks(root: Path) -> None:
    stdout_path = root / "selfcheck.stdout"
    stderr_path = root / "selfcheck.stderr"

    # A marker written only to stdout must be detected.
    stdout_path.write_text("stdout noise\n" + INJECTED_SECRET + "\n")
    stderr_path.write_text("stderr noise\n")
    stdout = read_capture(stdout_path)
    stderr = read_capture(stderr_path)
    require(marker_labels(stdout) == ["injected error"], "stdout-only marker was not detected")
    require(marker_labels(stderr) == [], "stderr-only check was contaminated")
    require(not captures_clean(stdout, stderr), "stdout-only marker was reported clean")

    # A marker appended after a clean read must be detected on the next read.
    stdout_path.write_text("clean\n")
    stderr_path.write_text("clean\n")
    require(captures_clean(read_capture(stdout_path), read_capture(stderr_path)), "clean captures were dirty")
    with stdout_path.open("a") as capture:
        capture.write(PANIC_SECRET + "\n")
    require(
        not captures_clean(read_capture(stdout_path), read_capture(stderr_path)),
        "late marker was not detected",
    )
    print("PASS capture self-check: stdout-only and late markers detected")


def json_lines(text: str) -> list[dict]:
    lines = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            lines.append(value)
    return lines


def check_problem(response: Response, status: int, code: str) -> str:
    require(response.status == status, f"status {response.status} differs from expected {status}")
    require(
        response.header("content-type") == "application/problem+json",
        "error response is not application/problem+json",
    )
    try:
        problem = json.loads(response.text())
    except json.JSONDecodeError:
        fail("error response body is not valid JSON")
    request_id = response.header("x-request-id")
    require(bool(request_id), "error response has no X-Request-Id")
    require(problem.get("code") == code, "problem code differs from the expected fixed code")
    require(problem.get("correlation_id") == request_id, "problem correlation differs from X-Request-Id")
    require(isinstance(problem.get("message"), str) and problem["message"] != "", "problem message is empty")
    return request_id


def require_response_clean(response: Response, label: str) -> None:
    observed = response.observed()
    for marker_label, marker in ALL_MARKERS:
        require(marker not in observed, f"{label} response exposed the synthetic {marker_label} marker")


class Server:
    def __init__(
        self,
        process: subprocess.Popen,
        port: int,
        stdout_path: Path,
        stderr_path: Path,
        stdout_file,
        stderr_file,
    ):
        self.process = process
        self.port = port
        self.stdout_path = stdout_path
        self.stderr_path = stderr_path
        self.stdout_file = stdout_file
        self.stderr_file = stderr_file

    def stop(self) -> None:
        try:
            _stop_process(self.process)
        finally:
            _unregister_child(self.process)
            self.stdout_file.close()
            self.stderr_file.close()


def start_server(app: Path, binary: Path, root: Path) -> Server:
    port = free_port()
    stdout_path = root / "stdout"
    stderr_path = root / "stderr"
    stdout_file = open(stdout_path, "wb")
    stderr_file = open(stderr_path, "wb")
    os.chmod(stdout_path, 0o600)
    os.chmod(stderr_path, 0o600)
    try:
        process = subprocess.Popen(
            [str(binary), "serve", "--host", "127.0.0.1", "--port", str(port)],
            cwd=app,
            env=server_env(root, port),
            stdin=subprocess.DEVNULL,
            stdout=stdout_file,
            stderr=stderr_file,
            start_new_session=True,
        )
    except OSError:
        stdout_file.close()
        stderr_file.close()
        fail("server process could not start")
    _register_child(process)
    return Server(process, port, stdout_path, stderr_path, stdout_file, stderr_file)


def wait_ready(server: Server) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if server.process.poll() is not None:
            fail("server exited during boot")
        try:
            with socket.create_connection(("127.0.0.1", server.port), timeout=1):
                return
        except OSError:
            time.sleep(0.05)
    fail("server did not start")


def probe(app: Path, binary: Path, root: Path) -> None:
    server = start_server(app, binary, root)
    results = []
    try:
        wait_ready(server)
        scenarios = [
            ("missing", None, None, 401, "unauthenticated", 0, 0, False, False, None),
            ("forged bearer", FORGED_TOKEN, None, 401, "unauthenticated", 0, 0, False, False, None),
            ("viewer role", VIEWER_TOKEN, None, 403, "forbidden", 0, 0, False, False, "role_missing"),
            ("wrong realm", WRONG_REALM_TOKEN, None, 403, "forbidden", 0, 0, False, False, "realm_mismatch"),
            (
                "missing membership",
                MISSING_MEMBERSHIP_TOKEN,
                None,
                403,
                "forbidden",
                0,
                0,
                False,
                False,
                "membership_missing",
            ),
            (
                "target mismatch",
                TARGET_MISMATCH_TOKEN,
                None,
                404,
                "not_found",
                0,
                0,
                False,
                False,
                "target_out_of_scope",
            ),
            (
                "channel mismatch",
                CHANNEL_MISMATCH_TOKEN,
                None,
                404,
                "not_found",
                0,
                0,
                False,
                False,
                "channel_mismatch",
            ),
            (
                "inactive channel",
                INACTIVE_CHANNEL_TOKEN,
                None,
                404,
                "not_found",
                0,
                0,
                False,
                False,
                "channel_inactive",
            ),
            (
                "noneditable target",
                NONEDITABLE_TOKEN,
                None,
                409,
                "state_conflict",
                0,
                0,
                False,
                False,
                "target_not_editable",
            ),
            ("wrong author", WRONG_AUTHOR_TOKEN, None, 403, "forbidden", 0, 0, False, False, "not_author"),
            (
                "unavailable authority",
                UNAVAILABLE_TOKEN,
                None,
                503,
                "authority_unavailable",
                0,
                0,
                True,
                False,
                None,
            ),
            ("valid", VALID_TOKEN, None, 204, None, 1, 1, False, False, "allow"),
            ("injected failure", VALID_TOKEN, "injected", 500, "internal_error", 2, 1, True, True, "allow"),
            ("panic", VALID_TOKEN, "panic", 500, "internal_error", 3, 1, True, True, "allow"),
        ]

        seen_ids: set[str] = set()
        for name, token, failure, status, code, entered, completed, expect_error, expect_redaction, reason in scenarios:
            response = call(server.port, token, failure)
            if code is None:
                require(response.status == status, f"{name} status {response.status} differs from {status}")
                request_id = response.header("x-request-id")
                require(bool(request_id), f"{name} response has no X-Request-Id")
                require(response.body == b"", f"{name} response body is not empty")
            else:
                request_id = check_problem(response, status, code)

            require(request_id not in seen_ids, "a request id was reused")
            seen_ids.add(request_id)
            results.append((name, response, request_id, status, entered, completed, expect_error, expect_redaction, reason))
    finally:
        server.stop()

    # The captures are complete only after the server has stopped.
    stdout = read_capture(server.stdout_path)
    stderr = read_capture(server.stderr_path)
    lines = json_lines(stdout) + json_lines(stderr)

    for name, response, request_id, status, entered, completed, expect_error, expect_redaction, reason in results:
        require(
            response.header("x-probe-action") == FIXED_ACTION,
            f"{name} response did not use the fixed action",
        )
        require(response.header("x-probe-realm") == FIXED_REALM, f"{name} response did not use the fixed realm")
        require(response.header("x-probe-target") == FIXED_TARGET, f"{name} response did not use the fixed target")
        require(
            response.header("x-probe-entered") == str(entered),
            f"{name} protected operation entry count differs from {entered}",
        )
        require(
            response.header("x-probe-completed") == str(completed),
            f"{name} protected operation completion count differs from {completed}",
        )
        require("no-store" in response.header("cache-control"), f"{name} response is cacheable")
        if status == 503:
            require(response.header("retry-after") == "1", "unavailable response lacks Retry-After: 1")
        require_response_clean(response, name)

        matching = [entry for entry in lines if entry.get("request_id") == request_id]
        require(
            any(str(entry.get("message", "")).startswith("GET ") and entry.get("status") == status for entry in matching),
            f"{name} runtime log lacks a completed request line",
        )
        error_lines = [entry for entry in matching if entry.get("level") == "error"]
        outcomes = [entry.get("outcome") for entry in matching if "outcome" in entry]
        if reason is None:
            require(not outcomes, f"{name} logged an unexpected decision outcome")
        else:
            require(outcomes == [reason], f"{name} logged the wrong decision outcome")
        if expect_error:
            require(len(error_lines) >= 1, f"{name} runtime log lacks a correlated error line")
            require(
                all(entry.get("request_id") == request_id for entry in error_lines),
                f"{name} error line has another correlation id",
            )
            require(
                all(isinstance(entry.get("type"), str) and entry["type"] for entry in error_lines),
                f"{name} error line lacks a Go error type",
            )
            if name == "panic":
                require(
                    any(isinstance(entry.get("stack"), str) and entry["stack"] for entry in error_lines),
                    "panic error line lacks a stack",
                )
            if expect_redaction:
                require(
                    any("[redacted]" in str(entry.get("message", "")) for entry in error_lines),
                    f"{name} runtime log does not show the redaction marker",
                )
        else:
            require(len(error_lines) == 0, f"{name} expected outcome was reported as an error")

        print(
            f"PASS scenario={name} status={status} correlation=ok "
            f"entered={entered} completed={completed} error_log={len(error_lines)}"
        )

    require(server.process.poll() is not None, "server did not stop before capture inspection")
    require_captures_clean(stdout, stderr, "runtime")
    print(
        "PASS runtime probe: 14 scenarios, 14 unique correlated requests, "
        "3 protected entries and 1 completed effect, 3 correlated failure logs, "
        "no synthetic markers in either capture"
    )


def control_default_logging(app: Path, root: Path) -> None:
    """Show that the pinned framework's default logger records raw failure text.

    This control removes the test-only redacting handler from a second
    disposable copy. It requires both known failure markers and rejects every
    credential marker in stdout and stderr after shutdown.
    """
    control_root = root / "control-default-logging"
    control_app = control_root / "app"
    shutil.copytree(app, control_app)
    bootstrap = control_app / "bootstrap" / "app.go"
    source = bootstrap.read_text()
    needle = "\t\tLogHandler: runtimeprobe.RedactLogs,\n"
    require(needle in source, "control bootstrap lacks the redacting log handler")
    bootstrap.write_text(source.replace(needle, "", 1))

    control_binary = control_root / "starter-control-default-logging"
    build(control_app, control_binary, root)
    server = start_server(control_app, control_binary, control_root)
    responses = []
    try:
        wait_ready(server)
        for failure in ("injected", "panic"):
            response = call(server.port, VALID_TOKEN, failure)
            request_id = check_problem(response, 500, "internal_error")
            require(bool(request_id), "control failure has no request id")
            require_response_clean(response, f"control {failure}")
            responses.append(response)
    finally:
        server.stop()

    stdout = read_capture(server.stdout_path)
    stderr = read_capture(server.stderr_path)
    combined = stdout + "\n" + stderr
    require(INJECTED_SECRET in combined, "default logging did not record the injected marker")
    require(PANIC_SECRET in combined, "default logging did not record the panic marker")
    for marker_label, marker in ALL_MARKERS:
        if marker in (INJECTED_SECRET, PANIC_SECRET):
            continue
        require(
            marker not in combined,
            f"default logging exposed the synthetic {marker_label} marker",
        )
    require(server.process.poll() is not None, "control server did not stop before capture inspection")
    print(
        "CONTROL default logging: injected marker present=yes panic marker present=yes "
        "credential markers present=no; both captures inspected after shutdown"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path, help="pinned Laravel Go starter tar.gz")
    parser.add_argument(
        "--control-default-logging",
        action="store_true",
        help="also show that the framework's default logger records raw failure text",
    )
    args = parser.parse_args()

    require(args.archive.is_file(), "starter archive does not exist")
    archive_bytes = args.archive.read_bytes()
    require(
        hashlib.sha256(archive_bytes).hexdigest() == STARTER_SHA256,
        "starter archive hash mismatch",
    )
    check_fixture()
    install_signal_handlers()

    with tempfile.TemporaryDirectory(prefix="lumio-runtime-probe-") as temp:
        root = Path(temp)
        try:
            process_self_check()
            run_command_self_checks(root)
            capture_self_checks(root)
            with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as archive:
                archive.extractall(root, filter="data")
            app = root / ("go-" + REVISION)
            require(app.is_dir(), "starter archive lacks the pinned root")
            overlay_fixture(app)
            binary = root / "starter-runtime-probe"
            build(app, binary, root)
            probe(app, binary, root)
            if args.control_default_logging:
                control_default_logging(app, root)
        finally:
            disable_signal_handlers()
            stop_registered_children()


if __name__ == "__main__":
    try:
        main()
    except ProbeInterrupted as exc:
        print(f"INTERRUPTED signal={exc.signum}; cleanup attempted", file=sys.stderr)
        raise SystemExit(128 + exc.signum)
    except ProbeError as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        raise SystemExit(1)
