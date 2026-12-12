#!/usr/bin/env python3
"""Strict GET /up variant of the TASK-28 health probe.

The strict binary keeps the framework Health: "/up" implementation, removes
servable local-disk mounts through framework configuration, refuses debug and
non-loopback configuration, and wraps the whole App in an outermost in-process
guard. Only GET /up reaches the framework; every other request gets an empty
404 with no redirect, Allow header, or response data.
"""
import argparse
import json
import os
import socket
import subprocess
import sys

import probe

EXPECTED_HEALTH = probe.EXPECTED_ROUTES[0]
CHECKS = []
RESIDUALS = []
REQUESTS = []

REJECTS = [
    ("head_up", "HEAD", "/up", None),
    ("options_up", "OPTIONS", "/up", None),
    ("options_star", "OPTIONS", "*", None),
    ("post_up", "POST", "/up", None),
    ("put_up", "PUT", "/up", None),
    ("up_slash", "GET", "/up/", None),
    ("double_up", "GET", "//up", None),
    ("encoded_up", "GET", "/%75p", None),
    ("query_up", "GET", "/up?probe=1", None),
    ("empty_query_up", "GET", "/up?", None),
    ("root", "GET", "/", None),
    ("api_version", "GET", "/api/version", None),
    ("probe", "GET", "/probe", None),
    ("reload", "GET", "/_laravel/reload", None),
    ("favicon", "GET", "/favicon.ico", None),
    ("favicon_slash", "GET", "/favicon.ico/", None),
    ("build_asset", "GET", "/build/probe.js", None),
    ("env_file", "GET", "/.env", None),
    ("go_mod", "GET", "/go.mod", None),
    ("missing", "GET", "/missing", None),
    ("missing_slash", "GET", "/missing/", None),
    ("storage_base", "GET", "/storage", None),
    ("storage_slash", "GET", "/storage/", None),
    ("storage_public_missing", "GET", "/storage/missing.txt", None),
    ("storage_private_missing", "GET", "/storage/private/local/missing.txt", None),
    ("storage_private_put", "PUT", "/storage/private/local/probe.txt", b"probe"),
]


def check(name, ok, detail=""):
    CHECKS.append({"name": name, "ok": bool(ok), "detail": str(detail)})


def residual(name, detail=""):
    RESIDUALS.append({"name": name, "detail": str(detail)})


def strict_env(app, port, debug=False, host="127.0.0.1", inventory=False):
    env, canary, key = probe.make_env(app, port, debug)
    env["SERVER_HOST"] = host
    env["SERVER_PORT"] = str(port)
    if inventory:
        env["PROBE_INVENTORY"] = "1"
    return env, canary, key


def port_closed_after_exit(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return False
    except OSError:
        return True


def expect_fail_closed(app, binary, name, argv, env, port, marker):
    try:
        result = subprocess.run(
            argv,
            cwd=app,
            env=env,
            capture_output=True,
            timeout=20,
        )
    except subprocess.TimeoutExpired:
        check(name + "_exited_nonzero", False, "timed out")
        return
    stdout = result.stdout.decode("utf-8", "replace")
    stderr = result.stderr.decode("utf-8", "replace")
    check(name + "_exited_nonzero", result.returncode != 0, "exit=%d" % result.returncode)
    check(name + "_reason", marker in stderr, repr(stderr[-400:]))
    check(name + "_stdout_empty", stdout == "", repr(stdout[:200]))
    check(
        name + "_stderr_no_host_echo",
        "http://" not in stderr and "0.0.0.0" not in stderr,
        repr(stderr[-400:]),
    )
    check(
        name + "_port_closed_after_exit",
        port_closed_after_exit(port),
        "observed after process exit, port=%d" % port,
    )


def do(port, name, method, path, headers=None, body=None):
    result = probe.http_request(port, method, path, headers, body)
    entry = {
        "name": name,
        "method": method,
        "path": path,
        "status": result["status"],
        "headers": {
            key: value
            for key, value in result["headers"].items()
            if key in probe.HEADER_NAMES
        },
        "body": result["body"],
        "body_length": len(result["body"]),
        "body_sha256": probe.sha256(result["body"]),
    }
    REQUESTS.append(entry)
    return entry


def by_name(name):
    for entry in REQUESTS:
        if entry["name"] == name:
            return entry
    raise KeyError(name)


def report():
    print("== strict runtime ==")
    print("python=" + sys.version.split()[0])
    print()
    print("== strict internal inventory after framework Configure ==")
    for route in INVENTORY:
        print(
            "  %-15s %-12s %s"
            % (
                "|".join(route["methods"]) or "ANY",
                route["uri"],
                route["handler"],
            )
        )
    print()
    print("== strict HTTP observations ==")
    for entry in REQUESTS:
        print(
            "  %-6s %-38s %3d len=%-3d %s"
            % (
                entry["method"],
                entry["path"],
                entry["status"],
                entry["body_length"],
                entry["headers"].get("content-type", "-"),
            )
        )
    print()
    print("== checks ==")
    failures = [item for item in CHECKS if not item["ok"]]
    for item in CHECKS:
        print(("  PASS " if item["ok"] else "  FAIL ") + item["name"] + (("  " + item["detail"]) if item["detail"] else ""))
    print("== residual internal features ==")
    if not RESIDUALS:
        print("  none")
    for item in RESIDUALS:
        print("  RESIDUAL " + item["name"] + (": " + item["detail"] if item["detail"] else ""))
    print(
        "RESULT strict_observation_failures=%d residual_internal=%d"
        % (len(failures), len(RESIDUALS))
    )
    return 1 if failures else 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", required=True)
    parser.add_argument("--binary", required=True)
    args = parser.parse_args()

    app = os.path.abspath(args.app)
    binary = os.path.abspath(args.binary)
    global INVENTORY
    INVENTORY = []

    # Inventory-only run: no listener. This is a diagnostic, not a serving CLI
    # path; the normal binary accepts no arguments.
    inventory_port = probe.free_port()
    env, _, _ = strict_env(app, inventory_port, inventory=True)
    try:
        result = subprocess.run([binary], cwd=app, env=env, capture_output=True, timeout=30)
        stdout = result.stdout.decode("utf-8", "replace")
        stderr = result.stderr.decode("utf-8", "replace")
        routes = json.loads(stdout) if result.returncode == 0 else None
    except (subprocess.TimeoutExpired, json.JSONDecodeError) as error:
        result = None
        routes = None
        stdout = ""
        stderr = str(error)
    check(
        "inventory_exit_zero",
        result is not None and result.returncode == 0,
        "" if result is not None and result.returncode == 0 else stderr[-400:],
    )
    check("inventory_port_closed_after_exit", port_closed_after_exit(inventory_port), "observed after process exit, port=%d" % inventory_port)
    if routes is not None:
        INVENTORY = [
            {
                "domain": route.get("domain", ""),
                "methods": route.get("methods", []),
                "uri": route.get("uri", ""),
                "name": route.get("name", ""),
                "handler": route.get("handler", ""),
                "middleware": route.get("middleware", []),
            }
            for route in routes
        ]
        check("inventory_only_health", INVENTORY == [EXPECTED_HEALTH], repr(INVENTORY))
        check(
            "storage_mounts_removed_by_config",
            not any("storage" in route["uri"] for route in INVENTORY),
            repr(INVENTORY),
        )
    else:
        check("inventory_only_health", False, "inventory JSON unavailable")
        check("storage_mounts_removed_by_config", False, "inventory JSON unavailable")

    public = os.path.join(app, "public", "favicon.ico")
    public_hash = ""
    if os.path.isfile(public):
        with open(public, "rb") as handle:
            public_hash = probe.sha256(handle.read())
    check("seeded_public_asset_still_present", public_hash == probe.FAVICON_SHA256, public_hash)
    residual(
        "public_static_asset_present_but_unreachable",
        "public/favicon.ico is present (%s); the guard rejects it" % public_hash[:16],
    )

    debug_port = probe.free_port()
    env, _, _ = strict_env(app, debug_port, debug=True)
    expect_fail_closed(app, binary, "debug_config", [binary], env, debug_port, "strict: refused: debug")

    nonloopback_port = probe.free_port()
    env, _, _ = strict_env(app, nonloopback_port, host="0.0.0.0")
    expect_fail_closed(
        app,
        binary,
        "nonloopback_bind",
        [binary],
        env,
        nonloopback_port,
        "strict: refused: non-loopback",
    )

    cli_port = probe.free_port()
    env, _, _ = strict_env(app, cli_port)
    expect_fail_closed(
        app,
        binary,
        "cli_argument",
        [binary, "serve", "--host", "0.0.0.0", "--port", str(cli_port)],
        env,
        cli_port,
        "strict: refused: arguments",
    )

    port = probe.free_port()
    env, canary, key = strict_env(app, port)
    proc = subprocess.Popen(
        [binary],
        cwd=app,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if not probe.wait_ready(proc, port):
        stopped = probe.stop_server(proc)
        check("strict_server_started", False, stopped["stderr"][-1000:])
        return report()
    check("strict_server_started", True)

    allowed = do(port, "up", "GET", "/up")
    for name, method, path, body in REJECTS:
        do(port, name, method, path, body=body)
    stopped = probe.stop_server(proc)
    output = stopped["stdout"] + stopped["stderr"]

    check(
        "allowed_up_uses_framework_health",
        allowed["status"] == 200
        and allowed["body_length"] == probe.UP_BODY_LENGTH
        and allowed["body_sha256"] == probe.UP_BODY_SHA256
        and b"Application up" in allowed["body"],
        "status=%d sha256=%s len=%d"
        % (allowed["status"], allowed["body_sha256"], allowed["body_length"]),
    )
    check(
        "allowed_up_request_id",
        bool(probe.REQUEST_ID.match(allowed["headers"].get("x-request-id", ""))),
        allowed["headers"].get("x-request-id", ""),
    )
    check(
        "allowed_up_no_secret",
        canary.encode() not in allowed["body"] and key.encode() not in allowed["body"],
        "",
    )
    check("strict_exit_zero", stopped["returncode"] == 0 and not stopped["timed_out"], repr(stopped["returncode"]))
    check("strict_stdout_empty", stopped["stdout"] == "", repr(stopped["stdout"][:200]))
    check("strict_stderr_has_startup", "strict server listening" in stopped["stderr"], "")
    check(
        "strict_startup_has_no_host_echo",
        "http://" not in stopped["stderr"] and "127.0.0.1" not in stopped["stderr"],
        repr(stopped["stderr"][:300]),
    )
    check("strict_output_has_no_secret", canary not in output and key not in output, "")
    words = probe.fail_words(output)
    check("strict_output_has_no_error_marker", not words, ",".join(words))

    rejected = []
    for name, _, path, _ in REJECTS:
        entry = by_name(name)
        if (
            entry["status"] != 404
            or entry["body"] != b""
            or "location" in entry["headers"]
            or "allow" in entry["headers"]
        ):
            rejected.append("%s status=%d len=%d" % (name, entry["status"], entry["body_length"]))
        if entry["body"]:
            rejected.append(name + "_data")
    check("all_non_get_up_rejected_empty_without_redirect", not rejected, ",".join(rejected))

    guard_headers = []
    for name, _, _, _ in REJECTS:
        entry = by_name(name)
        if (
            entry["headers"].get("cache-control") != "no-store"
            or entry["headers"].get("x-content-type-options") != "nosniff"
        ):
            guard_headers.append(name)
    check("all_rejections_have_guard_headers", not guard_headers, ",".join(guard_headers))

    leaks = [
        entry["name"]
        for entry in REQUESTS
        if canary.encode() in entry["body"] or key.encode() in entry["body"]
    ]
    check("strict_bodies_have_no_secret", not leaks, ",".join(leaks))
    check(
        "favicon_is_not_served",
        by_name("favicon")["body_length"] == 0
        and by_name("favicon")["body_sha256"] != probe.FAVICON_SHA256,
        "len=%d" % by_name("favicon")["body_length"],
    )
    check(
        "reload_is_not_streamed",
        by_name("reload")["status"] == 404 and b"event:" not in by_name("reload")["body"],
        "status=%d" % by_name("reload")["status"],
    )
    for name in ("encoded_up", "query_up", "empty_query_up", "options_star"):
        entry = by_name(name)
        check(
            name + "_exact_request_target_rejected",
            entry["status"] == 404
            and entry["body"] == b""
            and "location" not in entry["headers"]
            and "allow" not in entry["headers"],
            "status=%d len=%d" % (entry["status"], entry["body_length"]),
        )

    residual(
        "health_head_internal_but_unreachable",
        "route inventory advertises GET|HEAD; the guard permits GET only",
    )
    residual(
        "debug_reload_present_but_refused",
        "framework debug path remains in the binary; APP_DEBUG=true exits before listening",
    )
    residual(
        "public_static_and_debug_need_outer_guard",
        "framework configuration removes storage mounts but has no switch for the public directory or debug reload",
    )
    return report()


if __name__ == "__main__":
    sys.exit(main())
