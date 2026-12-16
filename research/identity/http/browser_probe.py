"""Loopback browser transport probe launcher for TASK-29 research.

Starts the sibling synthetic server.py on 127.0.0.1 with an ephemeral port and
a 3-second guest lifetime, runs browser.mjs against that loopback origin, and
always stops the server and removes its temporary directory (including any
browser profile placed under it). server.py always receives --proof-file
<tempdir>/proofs and browser.mjs receives LUMIO_PROOF_FILE pointing at that
mode-0600 file for out-of-band proof delivery. Research only; never production
code.

Node receives a minimal environment. Captured Node and server output is written
to private mode-0600 files inside the mode-0700 temporary directory, parsed
strictly against fixed allowlists, scanned for proof values and `synthetic-`,
and never echoed raw. Only fixed PASS/Chrome/SUMMARY lines are printed on
success and one fixed failure line on any error or cancellation.

Limits: loopback synthetic fixture only. The browser consumed-challenge
exchange check sends a fresh Idempotency-Key; it proves denial after challenge
consumption, not same-key command replay/idempotency (covered by offline and
native fixtures; the HTTP probe checks key format only). The cross-origin
browser attempt check observes fetch rejection with unchanged proof file and
cookie jar; it cannot alone distinguish CORS rejection from server-side origin
denial, which raw HTTP tests assert with a 403 origin check. No TLS, real CSRF
cryptography, provider verification, persistence, or production identity
routes are validated.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
DEFAULT_PLAYWRIGHT_CORE = (
    REPO_ROOT / "research/viewer-prototype/node_modules/playwright-core"
)
SERVER = HERE / "server.py"
BROWSER = HERE / "browser.mjs"

LOOPBACK_BASE_RE = re.compile(r"^http://127\.0\.0\.1:\d+$")
PORT_RE = re.compile(r"^[1-9][0-9]{0,4}$")
CHROME_LINE_RE = re.compile(r"^Chrome \d+\.\d+\.\d+(?:\.\d+)?$")
PROOF_LINE_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12} "
    r"[\x21-\x7e]{1,2048}$"
)

EXPECTED_PASS_LINES = (
    "PASS guest.start 201 raw Set-Cookie host-only Secure HttpOnly SameSite=Lax; no-store; document.cookie hidden",
    "PASS csrf rejection registration.start 403 forbidden problem no-store no Set-Cookie; cookie jar unchanged",
    "PASS registration.start 202 challenge no Set-Cookie no-store; cookie jar unchanged",
    "PASS out-of-band proof file mode 0600, single canonical line; proof kept out of URL, HTML, and logs",
    "PASS GET /test/proof/<challenge_id> 404 generic problem no-store; proof absent from body and headers",
    "PASS cross-origin browser attempt failed without effect (server-side origin 403 asserted in raw HTTP tests); proof file line count and content unchanged; cookie jar unchanged",
    "PASS identity.exchange 201 account/session ids, raw headers no Set-Cookie no-store; bearer token body-only; storage empty; URL unchanged",
    "PASS consumed-challenge exchange denied 403 forbidden problem with fresh Idempotency-Key; command-key replay not modeled here; no-store; no access token or proof; cookie jar unchanged",
    "PASS expired lumio_guest cookie removed; registration.start without csrf 202 no-store",
    "PASS no pageerror, console error, or failed loopback request observed",
    "PASS browser transport probe passed",
)

ALLOWED_FAILURE_LINES = frozenset(
    {
        "FAIL browser: invalid invocation",
        "FAIL browser: playwright core unavailable",
        "FAIL browser: browser launch failed",
        "FAIL browser: deadline exceeded",
        "FAIL browser: probe assertion failed",
        "FAIL browser: internal probe failure",
    }
)

SERVER_ALLOWED_LINES = frozenset(
    {
        "invalid probe configuration",
        "unable to start probe server",
        "unable to write port file",
    }
)

FIXED_FAILURE_LINE = "FAIL browser_probe: probe failed"

SERVER_LIFETIME = 3
DEFAULT_TIMEOUT = 60
PORT_WAIT_SECONDS = 15.0
NODE_STOP_GRACE = 3.0
NODE_KILL_WAIT = 2.0
SERVER_STOP_GRACE = 5.0
SERVER_KILL_WAIT = 2.0
OUTPUT_LIMIT = 1024 * 1024
PROOF_FILE_LIMIT = 65536


class ProbeError(RuntimeError):
    pass


class ProbeCancelled(ProbeError):
    pass


def _positive_timeout(value: str) -> int:
    if not isinstance(value, str) or not value.isdigit():
        raise argparse.ArgumentTypeError("timeout must be a positive integer")
    parsed = int(value)
    if not 1 <= parsed <= 300:
        raise argparse.ArgumentTypeError("timeout must be between 1 and 300 seconds")
    return parsed


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description=(
            "Run the loopback-only real browser identity transport probe "
            "(research fixture)."
        )
    )
    parser.add_argument(
        "--timeout",
        type=_positive_timeout,
        default=DEFAULT_TIMEOUT,
        help="bounded browser runtime in seconds (default: 60)",
    )
    return parser.parse_args(argv)


def resolve_playwright_core() -> Path:
    configured = os.environ.get("LUMIO_PLAYWRIGHT_CORE")
    if configured is not None:
        if not configured.strip():
            raise ProbeError("playwright configuration invalid")
        path = Path(configured)
    else:
        path = DEFAULT_PLAYWRIGHT_CORE
    if not path.exists() or not path.is_dir():
        raise ProbeError("playwright missing")
    if not os.access(path, os.R_OK | os.X_OK):
        raise ProbeError("playwright unreadable")
    package = path / "package.json"
    if not package.is_file() or not os.access(package, os.R_OK):
        raise ProbeError("playwright package incomplete")
    return path.resolve()


def require_file(path: Path, label: str) -> None:
    if not path.is_file() or not os.access(path, os.R_OK):
        raise ProbeError(f"{label} missing or unreadable")


def verify_tempdir_mode(path: Path) -> None:
    try:
        info = os.stat(path)
    except OSError:
        raise ProbeError("temporary directory missing") from None
    if not stat.S_ISDIR(info.st_mode):
        raise ProbeError("temporary path not directory")
    if stat.S_IMODE(info.st_mode) != 0o700:
        raise ProbeError("temporary directory mode invalid")


def create_private_output(path: Path):
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError:
        raise ProbeError("private output creation failed") from None
    try:
        os.fchmod(fd, 0o600)
    except OSError:
        os.close(fd)
        raise ProbeError("private output mode failed") from None
    return os.fdopen(fd, "wb")


def prepare_private_output(path: Path) -> None:
    with create_private_output(path):
        pass
    info = os.stat(path)
    if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600:
        raise ProbeError("private output mode invalid")


def build_node_env(
    playwright_core: Path, proof_file: Path, browser_tmp: Path
) -> dict[str, str]:
    env = {}
    for name in ("PATH", "HOME"):
        value = os.environ.get(name)
        if value:
            env[name] = value
    env["TMPDIR"] = str(browser_tmp)
    env["LUMIO_PLAYWRIGHT_CORE"] = str(playwright_core)
    env["LUMIO_PROOF_FILE"] = str(proof_file)
    for name in ("LUMIO_CHROME_PATH", "LUMIO_CHROME_CHANNEL"):
        value = os.environ.get(name)
        if value:
            env[name] = value
    return env


def verify_proof_file(path: Path, *, require_lines: bool) -> list[str]:
    try:
        info = os.stat(path)
    except OSError:
        raise ProbeError("proof file missing") from None
    if not stat.S_ISREG(info.st_mode):
        raise ProbeError("proof file not regular")
    mode = stat.S_IMODE(info.st_mode)
    if mode != 0o600 or mode & 0o077:
        raise ProbeError("proof file mode invalid")
    if not os.access(path, os.R_OK):
        raise ProbeError("proof file unreadable")
    try:
        with path.open("rb") as stream:
            data = stream.read(PROOF_FILE_LIMIT + 1)
    except OSError:
        raise ProbeError("proof file unreadable") from None
    if len(data) > PROOF_FILE_LIMIT:
        raise ProbeError("proof file oversized")
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        raise ProbeError("proof file not canonical ASCII") from None
    if not text:
        if require_lines:
            raise ProbeError("proof file empty")
        return []
    if "\r" in text or not text.endswith("\n"):
        raise ProbeError("proof file lines not canonical")
    lines = text[:-1].split("\n")
    values = []
    for line in lines:
        if not PROOF_LINE_RE.fullmatch(line):
            raise ProbeError("proof file line not canonical")
        values.append(line.split(" ", 1)[1])
    if require_lines and not values:
        raise ProbeError("proof file empty")
    return values


def wait_for_port(
    proc: subprocess.Popen, port_file: Path, timeout: float, cancel_check
) -> int:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cancel_check()
        code = proc.poll()
        if code is not None:
            raise ProbeError("server exited before port")
        try:
            text = port_file.read_text(encoding="ascii")
        except FileNotFoundError:
            text = None
        except (OSError, UnicodeError):
            raise ProbeError("server port file unreadable") from None
        if text is not None:
            candidate = text.strip()
            if candidate:
                if not PORT_RE.fullmatch(candidate):
                    raise ProbeError("server port file malformed")
                port = int(candidate)
                if not 1 <= port <= 65535:
                    raise ProbeError("server port out of range")
                return port
        time.sleep(0.05)
    raise ProbeError("server port timeout")


def pid_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def group_exists(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_group_gone(proc: subprocess.Popen, pgid: int, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        proc.poll()
        if proc.returncode is not None and not group_exists(pgid):
            return True
        time.sleep(0.05)
    proc.poll()
    return proc.returncode is not None and not group_exists(pgid)


def stop_process_group(proc: subprocess.Popen, grace: float, kill_wait: float) -> bool:
    pgid = proc.pid
    if proc.poll() is None or group_exists(pgid):
        try:
            os.killpg(pgid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        if wait_group_gone(proc, pgid, grace):
            return True
        try:
            os.killpg(pgid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        if wait_group_gone(proc, pgid, kill_wait):
            return True
        return False
    try:
        proc.wait(timeout=kill_wait)
    except subprocess.TimeoutExpired:
        return False
    return proc.poll() is not None and not group_exists(pgid)


def stop_server(proc: subprocess.Popen, grace: float, kill_wait: float) -> bool:
    if proc.poll() is None:
        try:
            proc.terminate()
        except OSError:
            pass
        try:
            proc.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=kill_wait)
            except subprocess.TimeoutExpired:
                return False
    else:
        try:
            proc.wait(timeout=0.1)
        except subprocess.TimeoutExpired:
            return False
    return proc.poll() is not None and not pid_exists(proc.pid)


def remove_tempdir(path: Path) -> bool:
    for _attempt in range(3):
        try:
            shutil.rmtree(path)
        except FileNotFoundError:
            return True
        except OSError:
            time.sleep(0.1)
        if not path.exists():
            return True
    return not path.exists()


def read_captured_bytes(path: Path) -> bytes:
    try:
        with path.open("rb") as stream:
            data = stream.read(OUTPUT_LIMIT + 1)
    except OSError:
        raise ProbeError("captured output unreadable") from None
    if len(data) > OUTPUT_LIMIT:
        raise ProbeError("captured output oversized")
    return data


def parse_output_lines(data: bytes) -> list[str]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ProbeError("unexpected output encoding") from None
    if not text:
        return []
    if "\r" in text or not text.endswith("\n"):
        raise ProbeError("unexpected output framing")
    lines = text[:-1].split("\n")
    for line in lines:
        if not line:
            raise ProbeError("unexpected empty output line")
        for character in line:
            code = ord(character)
            if code < 0x20 or code == 0x7F:
                raise ProbeError("unexpected control character in output")
    return lines


def validate_node_lines(stdout_lines: list[str], stderr_lines: list[str]) -> None:
    for line in stdout_lines + stderr_lines:
        if (
            CHROME_LINE_RE.fullmatch(line) is None
            and line not in EXPECTED_PASS_LINES
            and line not in ALLOWED_FAILURE_LINES
        ):
            raise ProbeError("unexpected node output")


def scan_leakage(data: bytes, proof_values: list[str]) -> None:
    if b"synthetic-" in data:
        raise ProbeError("output leakage")
    for value in proof_values:
        try:
            encoded = value.encode("ascii")
        except UnicodeEncodeError:
            raise ProbeError("proof value not ASCII") from None
        if encoded and encoded in data:
            raise ProbeError("output leakage")


def validate_server_output(
    server_stdout: bytes, server_stderr: bytes, proof_values: list[str]
) -> None:
    for data in (server_stdout, server_stderr):
        scan_leakage(data, proof_values)
        for line in parse_output_lines(data):
            if line not in SERVER_ALLOWED_LINES:
                raise ProbeError("unexpected server output")


def validate_success(
    browser_out: bytes,
    browser_err: bytes,
    server_out: bytes,
    server_err: bytes,
    proof_values: list[str],
) -> list[str]:
    if not proof_values:
        raise ProbeError("missing proof values")
    scan_leakage(browser_out, proof_values)
    scan_leakage(browser_err, proof_values)
    stdout_lines = parse_output_lines(browser_out)
    stderr_lines = parse_output_lines(browser_err)
    validate_node_lines(stdout_lines, stderr_lines)
    if stderr_lines:
        raise ProbeError("unexpected node stderr")
    if len(stdout_lines) != len(EXPECTED_PASS_LINES) + 1:
        raise ProbeError("incomplete node output")
    if CHROME_LINE_RE.fullmatch(stdout_lines[0]) is None:
        raise ProbeError("invalid chrome line")
    if tuple(stdout_lines[1:]) != EXPECTED_PASS_LINES:
        raise ProbeError("unexpected node pass sequence")
    validate_server_output(server_out, server_err, proof_values)
    return stdout_lines


def install_signal_handlers(on_signal):
    previous = {}
    for name in ("SIGTERM", "SIGINT", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            previous[sig] = signal.signal(
                sig, lambda signum, frame: on_signal(signum)
            )
        except (ValueError, OSError):
            continue
    return previous


def restore_signal_handlers(previous) -> None:
    for sig, handler in previous.items():
        try:
            signal.signal(sig, handler)
        except (ValueError, OSError):
            pass


def main(argv=None) -> int:
    args = parse_args(argv)
    cancellation = {"signal": 0}

    def record_signal(signum):
        if cancellation["signal"] == 0:
            cancellation["signal"] = signum

    def check_cancel():
        if cancellation["signal"] != 0:
            raise ProbeCancelled()

    previous_handlers = install_signal_handlers(record_signal)

    tempdir = None
    server_proc = None
    node_proc = None
    node_exit = None
    node_timed_out = False
    failure = False
    cleanup_failed = False
    output_failed = False
    proof_values = []
    paths = {}
    raw_outputs = {
        "browser_out": b"",
        "browser_err": b"",
        "server_out": b"",
        "server_err": b"",
    }

    try:
        check_cancel()
        playwright_core = resolve_playwright_core()
        node_binary = shutil.which("node")
        if node_binary is None:
            raise ProbeError("node missing")
        require_file(SERVER, "server fixture")
        require_file(BROWSER, "browser fixture")
        check_cancel()

        tempdir = Path(tempfile.mkdtemp(prefix="lumio-browser-probe-"))
        try:
            tempdir.chmod(0o700)
        except OSError:
            raise ProbeError("temporary directory mode") from None
        verify_tempdir_mode(tempdir)
        port_file = tempdir / "port"
        browser_tmp = tempdir / "browser-tmp"
        browser_tmp.mkdir(mode=0o700)
        proof_file = tempdir / "proofs"
        paths = {
            "browser_out": tempdir / "browser.out",
            "browser_err": tempdir / "browser.err",
            "server_out": tempdir / "server.out",
            "server_err": tempdir / "server.err",
        }
        for path in paths.values():
            prepare_private_output(path)
        check_cancel()

        server_command = [
            sys.executable,
            "-B",
            str(SERVER),
            "--port-file",
            str(port_file),
            "--lifetime",
            str(SERVER_LIFETIME),
            "--proof-file",
            str(proof_file),
        ]
        with paths["server_out"].open("wb") as server_out_stream, paths[
            "server_err"
        ].open("wb") as server_err_stream:
            server_proc = subprocess.Popen(
                server_command,
                cwd=str(HERE),
                stdout=server_out_stream,
                stderr=server_err_stream,
            )
        check_cancel()
        port = wait_for_port(
            server_proc, port_file, PORT_WAIT_SECONDS, check_cancel
        )
        base = f"http://127.0.0.1:{port}"
        if not LOOPBACK_BASE_RE.fullmatch(base):
            raise ProbeError("refusing non-loopback base URL")
        verify_proof_file(proof_file, require_lines=False)
        check_cancel()

        node_env = build_node_env(playwright_core, proof_file, browser_tmp)
        with paths["browser_out"].open("wb") as browser_out_stream, paths[
            "browser_err"
        ].open("wb") as browser_err_stream:
            node_proc = subprocess.Popen(
                [node_binary, str(BROWSER), base],
                cwd=str(HERE),
                env=node_env,
                stdout=browser_out_stream,
                stderr=browser_err_stream,
                start_new_session=True,
            )
        deadline = time.monotonic() + args.timeout
        while True:
            check_cancel()
            code = node_proc.poll()
            if code is not None:
                node_exit = code
                break
            if time.monotonic() >= deadline:
                node_timed_out = True
                break
            time.sleep(0.05)
        if node_timed_out:
            failure = True
        else:
            check_cancel()
            if node_exit == 0:
                proof_values = verify_proof_file(proof_file, require_lines=True)
            else:
                failure = True
    except (ProbeError, OSError):
        failure = True
    finally:
        if node_proc is not None:
            if not stop_process_group(node_proc, NODE_STOP_GRACE, NODE_KILL_WAIT):
                cleanup_failed = True
        if server_proc is not None:
            if not stop_server(server_proc, SERVER_STOP_GRACE, SERVER_KILL_WAIT):
                cleanup_failed = True
        if paths:
            try:
                for key, path in paths.items():
                    raw_outputs[key] = read_captured_bytes(path)
            except ProbeError:
                output_failed = True
        if tempdir is not None:
            if not remove_tempdir(tempdir):
                cleanup_failed = True
        restore_signal_handlers(previous_handlers)

    if not output_failed:
        try:
            captured_stdout_lines = parse_output_lines(raw_outputs["browser_out"])
            captured_stderr_lines = parse_output_lines(raw_outputs["browser_err"])
            validate_node_lines(captured_stdout_lines, captured_stderr_lines)
            validate_server_output(
                raw_outputs["server_out"],
                raw_outputs["server_err"],
                proof_values,
            )
        except ProbeError:
            output_failed = True

    if cancellation["signal"] != 0:
        failure = True
    if cleanup_failed or output_failed or node_timed_out:
        failure = True
    if node_exit is None or node_exit != 0:
        failure = True

    if failure:
        print(FIXED_FAILURE_LINE, file=sys.stderr)
        sys.stderr.flush()
        return 1

    try:
        validated_lines = validate_success(
            raw_outputs["browser_out"],
            raw_outputs["browser_err"],
            raw_outputs["server_out"],
            raw_outputs["server_err"],
            proof_values,
        )
    except ProbeError:
        print(FIXED_FAILURE_LINE, file=sys.stderr)
        sys.stderr.flush()
        return 1

    for line in validated_lines:
        print(line)
    print(
        "SUMMARY browser_probe passed: loopback server stopped and "
        "temporary directory removed"
    )
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
