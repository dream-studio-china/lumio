#!/usr/bin/env python3
"""Probe the pinned Laravel Go starter with a minimal /up-only bootstrap.

The build stage copies bootstrap_app.go.tmpl over bootstrap/app.go. This probe
starts that binary on 127.0.0.1 inside a Linux arm64 container with no network,
reads the effective route table, and records HTTP behavior. It does not edit
the starter, start a database, build Vue, or register sample routes.
"""
import argparse
import base64
import hashlib
import http.client
import json
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import time

UP_BODY_SHA256 = "800a990a8f30f7398bc24bed6173c4b60f449560936579b16790960562e3ca35"
UP_BODY_LENGTH = 212
FAVICON_SHA256 = "612b32ed90c476596b365ac6494aa26432e7ec2d37eac4729cf431c43c0af90b"
FAVICON_LENGTH = 15086
REQUEST_ID = re.compile(r"^[0-9a-f]{32}$")

EXPECTED_ROUTES = [
    {
        "domain": "",
        "methods": ["GET", "HEAD"],
        "uri": "/up",
        "name": "",
        "handler": "health check",
        "middleware": [],
    },
    {
        "domain": "",
        "methods": ["GET", "HEAD", "PUT"],
        "uri": "/storage/private/local/{path...}",
        "name": "storage.local",
        "handler": "go.laravel.com.mountedDisk.serve",
        "middleware": ["go.laravel.com.unparsedBody"],
    },
    {
        "domain": "",
        "methods": ["GET", "HEAD", "PUT"],
        "uri": "/storage/{path...}",
        "name": "storage.public",
        "handler": "go.laravel.com.mountedDisk.serve",
        "middleware": ["go.laravel.com.unparsedBody"],
    },
]

HEADER_NAMES = (
    "allow",
    "cache-control",
    "content-length",
    "content-security-policy",
    "content-type",
    "location",
    "server",
    "x-accel-buffering",
    "x-content-type-options",
    "x-frame-options",
    "x-powered-by",
    "x-request-id",
)

STATE = {
    "checks": [],
    "conflicts": [],
    "requests": [],
    "routes": [],
}


def check(name, ok, detail=""):
    STATE["checks"].append({"name": name, "ok": bool(ok), "detail": str(detail)})
    return bool(ok)


def conflict(name, detail):
    STATE["conflicts"].append({"name": name, "detail": str(detail)})


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def make_env(app, port, debug):
    canary = "health-probe-canary-" + secrets.token_hex(8)
    key = "base64:" + base64.b64encode(secrets.token_bytes(32)).decode("ascii")
    env = {
        "PATH": "/usr/local/go/bin:/usr/bin:/bin",
        "HOME": "/tmp",
        "TMPDIR": "/tmp",
        "PWD": app,
        "APP_NAME": canary,
        "APP_ENV": "production",
        "APP_DEBUG": "true" if debug else "false",
        "APP_KEY": key,
        "APP_URL": "http://127.0.0.1:%d" % port,
        "LOG_CHANNEL": "stderr",
        "LOG_LEVEL": "debug",
        "SESSION_DRIVER": "cookie",
        "CACHE_STORE": "memory",
        "QUEUE_CONNECTION": "sync",
        "BROADCAST_CONNECTION": "log",
        "MAIL_MAILER": "log",
        "FILESYSTEM_DISK": "local",
        "FEATURE_STORE": "memory",
        "INERTIA_SSR": "false",
        "OTEL_SDK_DISABLED": "true",
        "SERVER_SHUTDOWN_TIMEOUT": "5",
    }
    assert "DATABASE_URL" not in env
    return env, canary, key


def http_request(port, method, path, headers=None, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        data = response.read()
        fields = {}
        for name, value in response.getheaders():
            fields[name.lower()] = value
        return {"status": response.status, "headers": fields, "body": data}
    finally:
        conn.close()


def record(name, method, path, result, note=""):
    body = result["body"]
    text = None
    if result["headers"].get("content-type", "").split(";", 1)[0] in (
        "application/json",
        "text/html",
        "text/plain",
    ):
        text = body.decode("utf-8", "replace")
    entry = {
        "name": name,
        "method": method,
        "path": path,
        "status": result["status"],
        "headers": {
            key: value
            for key, value in result["headers"].items()
            if key in HEADER_NAMES
        },
        "body_length": len(body),
        "body_sha256": sha256(body),
        "body_prefix": (text[:160] if text is not None else body[:16].hex()),
        "body": body,
        "text": text,
        "note": note,
    }
    STATE["requests"].append(entry)
    return entry


def do(port, name, method, path, headers=None, body=None, note=""):
    return record(name, method, path, http_request(port, method, path, headers, body), note)


def by_name(name):
    for entry in STATE["requests"]:
        if entry["name"] == name:
            return entry
    raise KeyError(name)


def start_server(binary, app, env, port):
    return subprocess.Popen(
        [binary, "serve", "--host", "127.0.0.1", "--port", str(port)],
        cwd=app,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def wait_ready(proc, port, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return False
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                return True
        except OSError:
            time.sleep(0.05)
    return False


def stop_server(proc):
    timed_out = False
    if proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
    try:
        stdout, stderr = proc.communicate(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
        stdout, stderr = proc.communicate()
        timed_out = True
    return {
        "returncode": proc.returncode,
        "stdout": stdout.decode("utf-8", "replace"),
        "stderr": stderr.decode("utf-8", "replace"),
        "timed_out": timed_out,
    }


def route_list(binary, app, env):
    result = subprocess.run(
        [binary, "route:list", "--json"],
        cwd=app,
        env=env,
        capture_output=True,
        timeout=60,
    )
    stdout = result.stdout.decode("utf-8", "replace")
    stderr = result.stderr.decode("utf-8", "replace")
    try:
        parsed = json.loads(stdout)
    except json.JSONDecodeError as error:
        parsed = None
        STATE["route_error"] = "route:list JSON: %s; stdout=%r stderr=%r" % (
            error,
            stdout[:500],
            stderr[:500],
        )
    return result.returncode, parsed, stdout, stderr


def normalize_route(route):
    return {
        "domain": route.get("domain", ""),
        "methods": route.get("methods", []),
        "uri": route.get("uri", ""),
        "name": route.get("name", ""),
        "handler": route.get("handler", ""),
        "middleware": route.get("middleware", []),
    }


def sse_probe(port, path, limit=8192):
    sock = socket.create_connection(("127.0.0.1", port), timeout=2)
    sock.settimeout(3)
    request = (
        "GET %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nConnection: close\r\n\r\n"
        % (path, port)
    ).encode("ascii")
    data = b""
    try:
        sock.sendall(request)
        while len(data) < limit:
            try:
                chunk = sock.recv(4096)
            except socket.timeout:
                break
            if not chunk:
                break
            data += chunk
            if b"event: version" in data and b"\n\n" in data.split(b"event: version", 1)[1]:
                break
    finally:
        sock.close()
    return data


def fail_words(blob):
    lower = blob.lower()
    return [
        word
        for word in (
            "panic:",
            "level=error",
            "connection refused",
            "dial tcp",
            "postgres://",
            "redis://",
            "database_url",
        )
        if word in lower
    ]


def report_routes():
    print("== effective route inventory ==")
    if not STATE["routes"]:
        print("  (no routes parsed)")
        return
    for route in STATE["routes"]:
        print(
            "  %-15s %-38s %-18s %s"
            % (
                "|".join(route["methods"]) or "ANY",
                route["uri"],
                route["name"] or "-",
                route["handler"],
            )
        )


def report_requests():
    print("== HTTP observations ==")
    for entry in STATE["requests"]:
        headers = entry["headers"]
        bits = []
        if "location" in headers:
            bits.append("location=" + headers["location"])
        if "allow" in headers:
            bits.append("allow=" + headers["allow"])
        if "x-request-id" in headers:
            bits.append("rid=" + ("ok" if REQUEST_ID.match(headers["x-request-id"]) else "bad"))
        if entry["name"] in ("up", "api_version_json", "missing_json", "debug_up"):
            bits.append("body=" + repr(entry["body_prefix"][:100]))
        print(
            "  %-6s %-34s %3d len=%-5d %s %s"
            % (
                entry["method"],
                entry["path"],
                entry["status"],
                entry["body_length"],
                entry["headers"].get("content-type", "-"),
                " ".join(bits),
            )
        )


def report_result():
    print("== checks ==")
    failures = [item for item in STATE["checks"] if not item["ok"]]
    for item in STATE["checks"]:
        print(("  PASS " if item["ok"] else "  FAIL ") + item["name"] + ("  " + item["detail"] if item["detail"] else ""))
    print("== boundary conflicts ==")
    if not STATE["conflicts"]:
        print("  none")
    for item in STATE["conflicts"]:
        print("  CONFLICT " + item["name"] + (": " + item["detail"] if item["detail"] else ""))
    print(
        "RESULT observation_failures=%d boundary_conflicts=%d"
        % (len(failures), len(STATE["conflicts"]))
    )
    if failures or STATE["conflicts"]:
        return 1
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", required=True)
    parser.add_argument("--binary", required=True)
    args = parser.parse_args()

    app = os.path.abspath(args.app)
    binary = os.path.abspath(args.binary)
    port = free_port()
    env, canary, app_key = make_env(app, port, debug=False)

    print("== runtime ==")
    print("python=" + sys.version.split()[0])
    print("app=" + app)
    print("binary=" + binary)
    print("loopback_port=%d" % port)
    print("database_url=unset")
    print("network=none")
    print()

    code, routes, route_stdout, route_stderr = route_list(binary, app, env)
    check("route_list_exit_zero", code == 0, "exit=%d" % code)
    check("route_list_json", routes is not None, STATE.get("route_error", ""))
    if routes is not None:
        STATE["routes"] = [normalize_route(route) for route in routes]
        check("route_inventory_matches_v030", STATE["routes"] == EXPECTED_ROUTES, repr(STATE["routes"]))
        health_routes = [r for r in STATE["routes"] if r["uri"] == "/up"]
        check(
            "application_registers_health",
            len(health_routes) == 1
            and health_routes[0]["methods"] == ["GET", "HEAD"]
            and health_routes[0]["handler"] == "health check",
            repr(health_routes),
        )
        extra = [r for r in STATE["routes"] if r["uri"] != "/up"]
        check(
            "extra_routes_are_only_framework_storage_mounts",
            all(r["handler"] == "go.laravel.com.mountedDisk.serve" for r in extra),
            repr(extra),
        )
        if extra:
            conflict(
                "effective_route_inventory",
                "framework adds %s"
                % ", ".join(
                    "%s %s" % ("|".join(r["methods"]), r["uri"]) for r in extra
                ),
            )
    report_routes()
    if route_stdout.strip() and routes is None:
        print("  route:list stdout: " + route_stdout[:500])
    if route_stderr.strip() and (code != 0 or routes is None):
        print("  route:list stderr: " + route_stderr[:500])
    print()

    proc = start_server(binary, app, env, port)
    if not wait_ready(proc, port):
        stopped = stop_server(proc)
        check("server_started", False, stopped["stderr"][-1000:])
        return report_result()
    check("server_started", True)

    do(port, "up", "GET", "/up")
    do(port, "up_head", "HEAD", "/up")
    do(port, "up_options", "OPTIONS", "/up")
    do(port, "up_post", "POST", "/up")
    do(port, "up_put", "PUT", "/up")
    do(port, "up_slash", "GET", "/up/")
    do(port, "double_up", "GET", "//up")
    do(port, "root", "GET", "/")
    do(port, "api_version", "GET", "/api/version")
    do(port, "api_version_json", "GET", "/api/version", {"Accept": "application/json"})
    do(port, "probe", "GET", "/probe")
    do(port, "reload_disabled", "GET", "/_laravel/reload")
    do(port, "favicon", "GET", "/favicon.ico")
    do(port, "favicon_head", "HEAD", "/favicon.ico")
    do(port, "favicon_slash", "GET", "/favicon.ico/")
    do(port, "favicon_dot", "GET", "/favicon.ico/.")
    do(port, "unclean_favicon", "GET", "/a/../favicon.ico")
    do(port, "build_asset", "GET", "/build/probe.js")
    do(port, "vite_manifest", "GET", "/build/.vite/manifest.json")
    do(port, "env_file", "GET", "/.env")
    do(port, "go_mod", "GET", "/go.mod")
    do(port, "missing", "GET", "/missing")
    do(port, "missing_json", "GET", "/missing", {"Accept": "application/json"})
    do(port, "missing_slash", "GET", "/missing/")
    do(port, "storage_base", "GET", "/storage")
    do(port, "storage_slash", "GET", "/storage/")
    do(port, "storage_public_missing", "GET", "/storage/missing.txt")
    do(port, "storage_private_missing", "GET", "/storage/private/local/missing.txt")
    do(port, "storage_private_put", "PUT", "/storage/private/local/probe.txt", body=b"probe")

    stopped = stop_server(proc)
    output = stopped["stdout"] + stopped["stderr"]
    check("server_exit_zero", stopped["returncode"] == 0 and not stopped["timed_out"], repr(stopped["returncode"]))
    check("stdout_empty", stopped["stdout"] == "", repr(stopped["stdout"][:200]))
    check("stderr_has_startup", "Server running at" in stopped["stderr"], "")
    check("output_has_no_secret", canary not in output and app_key not in output, "")
    words = fail_words(output)
    check("output_has_no_dependency_or_error_marker", not words, ",".join(words))
    print()

    health = by_name("up")
    health_body = health["body"]
    check("up_status_200", health["status"] == 200, str(health["status"]))
    check(
        "up_body_exact",
        health_body == bytes(
            b'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            b'<title>Application up</title>\n<style>html{min-height:100%;'
            b'background:linear-gradient(oklch(84.5% 0.143 164.978),#fff)}'
            b"</style></head><body></body></html>"
        )
        and sha256(health_body) == UP_BODY_SHA256
        and len(health_body) == UP_BODY_LENGTH,
        "sha256=%s len=%d" % (sha256(health_body), len(health_body)),
    )
    check(
        "up_no_secret_or_version",
        canary.encode() not in health_body
        and app_key.encode() not in health_body
        and b"0.3.0" not in health_body
        and b"go.laravel.com" not in health_body
        and b"DATABASE_URL" not in health_body,
        "",
    )
    check(
        "up_content_type",
        health["headers"].get("content-type") == "text/html; charset=utf-8",
        health["headers"].get("content-type", ""),
    )
    check(
        "up_request_id",
        bool(REQUEST_ID.match(health["headers"].get("x-request-id", ""))),
        health["headers"].get("x-request-id", ""),
    )
    check(
        "up_has_no_framework_server_header",
        "server" not in health["headers"] and "x-powered-by" not in health["headers"],
        repr(health["headers"]),
    )
    check(
        "up_bypasses_global_security_headers",
        "x-frame-options" not in health["headers"]
        and "x-content-type-options" not in health["headers"]
        and "content-security-policy" not in health["headers"],
        repr({k: v for k, v in health["headers"].items() if k in HEADER_NAMES}),
    )
    bad_ids = [
        entry["name"]
        for entry in STATE["requests"]
        if not REQUEST_ID.match(entry["headers"].get("x-request-id", ""))
    ]
    check("all_request_ids_are_32_hex", not bad_ids, ",".join(bad_ids))

    head = by_name("up_head")
    check(
        "head_up_200_empty",
        head["status"] == 200
        and head["body"] == b""
        and head["headers"].get("content-length") == str(UP_BODY_LENGTH),
        "len=%d content-length=%s" % (len(head["body"]), head["headers"].get("content-length", "")),
    )
    if head["status"] == 200:
        conflict(
            "health_head_allowed",
            "HEAD /up returns 200; the framework health route answers GET|HEAD, not GET-only",
        )
    for name in ("up_options", "up_post", "up_put"):
        entry = by_name(name)
        check(
            name + "_denied_without_allow",
            entry["status"] == 404 and "allow" not in entry["headers"],
            "status=%d allow=%r" % (entry["status"], entry["headers"].get("allow")),
        )
    for name in ("up_slash", "double_up", "missing_slash", "favicon_dot", "unclean_favicon"):
        entry = by_name(name)
        check(
            name + "_no_redirect",
            "location" not in entry["headers"],
            repr(entry["headers"].get("location")),
        )

    root = by_name("root")
    check(
        "root_404_without_welcome",
        root["status"] == 404
        and b"Welcome" not in root["body"]
        and b"laravelVersion" not in root["body"],
        "status=%d" % root["status"],
    )
    api = by_name("api_version")
    check(
        "api_version_404_without_version",
        api["status"] == 404 and b"0.3.0" not in api["body"] and b'"laravel"' not in api["body"],
        "status=%d" % api["status"],
    )
    api_json = by_name("api_version_json")
    check(
        "api_version_json_404",
        api_json["status"] == 404 and api_json["body"] == b'{"message":"Not Found"}',
        api_json["body_prefix"],
    )
    probe = by_name("probe")
    check(
        "probe_404",
        probe["status"] == 404 and b"Probe page" not in probe["body"],
        "status=%d" % probe["status"],
    )
    reload_disabled = by_name("reload_disabled")
    check(
        "reload_disabled_when_debug_false",
        reload_disabled["status"] == 404 and b"event:" not in reload_disabled["body"],
        "status=%d" % reload_disabled["status"],
    )
    missing = by_name("missing")
    check(
        "missing_404_generic",
        missing["status"] == 404
        and b"404 Not Found" in missing["body"]
        and b"goroutine" not in missing["body"]
        and b"/work/app" not in missing["body"],
        "status=%d" % missing["status"],
    )
    missing_json = by_name("missing_json")
    check(
        "missing_json_404",
        missing_json["status"] == 404 and missing_json["body"] == b'{"message":"Not Found"}',
        missing_json["body_prefix"],
    )

    favicon = by_name("favicon")
    check(
        "favicon_seeded_asset_exact",
        favicon["status"] == 200
        and favicon["body_length"] == FAVICON_LENGTH
        and favicon["body_sha256"] == FAVICON_SHA256,
        "sha256=%s len=%d" % (favicon["body_sha256"], favicon["body_length"]),
    )
    check(
        "favicon_content_type",
        favicon["headers"].get("content-type") == "image/vnd.microsoft.icon",
        favicon["headers"].get("content-type", ""),
    )
    favicon_head = by_name("favicon_head")
    check(
        "favicon_head_200_empty",
        favicon_head["status"] == 200
        and favicon_head["body"] == b""
        and favicon_head["headers"].get("content-length") == str(FAVICON_LENGTH),
        "status=%d len=%d" % (favicon_head["status"], len(favicon_head["body"])),
    )
    favicon_slash = by_name("favicon_slash")
    check(
        "favicon_trailing_slash_served_without_redirect",
        favicon_slash["status"] == 200
        and favicon_slash["body_sha256"] == FAVICON_SHA256
        and "location" not in favicon_slash["headers"],
        "status=%d" % favicon_slash["status"],
    )
    for name in ("build_asset", "vite_manifest", "env_file", "go_mod", "favicon_dot", "unclean_favicon"):
        entry = by_name(name)
        check(name + "_404", entry["status"] == 404, "status=%d" % entry["status"])
    if favicon["status"] == 200:
        conflict(
            "public_static_directory",
            "starter public/favicon.ico is served at /favicon.ico without a registered route",
        )

    for name in ("storage_base", "storage_slash", "storage_public_missing", "storage_private_missing", "storage_private_put"):
        entry = by_name(name)
        check(name + "_404", entry["status"] == 404, "status=%d" % entry["status"])
    leaks = [
        entry["name"]
        for entry in STATE["requests"]
        if canary.encode() in entry["body"] or app_key.encode() in entry["body"]
    ]
    check("all_primary_bodies_have_no_secret", not leaks, ",".join(leaks))
    redirects = [
        entry["name"]
        for entry in STATE["requests"]
        if "location" in entry["headers"]
    ]
    check("no_redirects_observed", not redirects, ",".join(redirects))
    report_requests()
    print()

    # Debug mode is a separate disposable run. It is not a production setting.
    debug_port = free_port()
    env, canary, app_key = make_env(app, debug_port, debug=True)
    proc = start_server(binary, app, env, debug_port)
    if not wait_ready(proc, debug_port):
        stopped = stop_server(proc)
        check("debug_server_started", False, stopped["stderr"][-1000:])
        return report_result()
    check("debug_server_started", True)
    do(debug_port, "debug_up", "GET", "/up")
    do(debug_port, "debug_root", "GET", "/")
    do(debug_port, "debug_missing", "GET", "/missing")
    do(debug_port, "debug_missing_json", "GET", "/missing", {"Accept": "application/json"})
    do(debug_port, "debug_up_slash", "GET", "/up/")
    sse = sse_probe(debug_port, "/_laravel/reload")
    stopped = stop_server(proc)
    output = stopped["stdout"] + stopped["stderr"]
    check("debug_exit_zero", stopped["returncode"] == 0 and not stopped["timed_out"], repr(stopped["returncode"]))
    check("debug_output_has_no_secret", canary not in output and app_key not in output, "")
    debug_leaks = [
        entry["name"]
        for entry in STATE["requests"]
        if entry["name"].startswith("debug_")
        and (canary.encode() in entry["body"] or app_key.encode() in entry["body"])
    ]
    check("all_debug_bodies_have_no_secret", not debug_leaks, ",".join(debug_leaks))
    debug_root = by_name("debug_root")
    check(
        "debug_root_404_without_welcome",
        debug_root["status"] == 404
        and b"Welcome" not in debug_root["body"]
        and b"laravelVersion" not in debug_root["body"],
        "status=%d" % debug_root["status"],
    )
    debug_health = by_name("debug_up")
    check(
        "debug_up_body_unchanged",
        debug_health["status"] == 200
        and debug_health["body_sha256"] == UP_BODY_SHA256
        and debug_health["body_length"] == UP_BODY_LENGTH,
        "sha256=%s len=%d" % (debug_health["body_sha256"], debug_health["body_length"]),
    )
    debug_missing_json = by_name("debug_missing_json")
    check(
        "debug_missing_json_404",
        debug_missing_json["status"] == 404
        and debug_missing_json["body"] == b'{"message":"Not Found"}',
        debug_missing_json["body_prefix"],
    )
    debug_up_slash = by_name("debug_up_slash")
    check(
        "debug_up_trailing_slash_404",
        debug_up_slash["status"] == 404 and "location" not in debug_up_slash["headers"],
        "status=%d" % debug_up_slash["status"],
    )
    debug_missing = by_name("debug_missing")
    check(
        "debug_404_no_stack_or_secret",
        debug_missing["status"] == 404
        and b"goroutine" not in debug_missing["body"]
        and b"runtime." not in debug_missing["body"]
        and b"/work/app" not in debug_missing["body"]
        and canary.encode() not in debug_missing["body"]
        and app_key.encode() not in debug_missing["body"],
        "status=%d" % debug_missing["status"],
    )
    words = fail_words(output)
    check("debug_output_has_no_dependency_or_error_marker", not words, ",".join(words))
    check("debug_404_has_no_error_marker", not fail_words(debug_missing["text"] or ""), "")
    check(
        "debug_reload_stream",
        sse.startswith(b"HTTP/1.1 200")
        and b"Content-Type: text/event-stream" in sse
        and b"event: version" in sse
        and b"data: " in sse,
        repr(sse[:240]),
    )
    if b"event: version" in sse:
        conflict(
            "debug_reload_endpoint",
            "APP_DEBUG=true exposes /_laravel/reload as an open event stream",
        )
    print()
    return report_result()


if __name__ == "__main__":
    sys.exit(main())
