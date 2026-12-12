"""Build a pinned, disposable Laravel Go starter and probe local HTTP responses.

The optional --browser check also mounts the built Vue page in a system browser and
follows Inertia links. It implies --vue and needs Chrome/Chromium, not a download.
"""
import argparse
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import subprocess
import tarfile
import tempfile
import time

REVISION = "c1de98e0c183109697b4be41db58730b1b06f450"
SHA256 = "c73c3c70b243b4bd91997bdd4f6843f945fda2121398f9551c57a55c791e3f74"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def build(app, binary):
    subprocess.run(["go", "build", "-mod=readonly", "-o", binary, "."],
                   cwd=app, check=True, timeout=300)


def group_exists(pgid):
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def stop_group(proc, grace):
    # The browser and its descendants share one process group. Stop the group,
    # then force it after the grace window.
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        deadline = time.monotonic() + grace
        while time.monotonic() < deadline:
            proc.poll()
            if not group_exists(proc.pid):
                return
            time.sleep(0.1)
    raise RuntimeError("browser process group did not exit")


def run_browser(app, command, timeout=180, grace=10):
    # starter_browser.mjs closes Chrome at its own 150 s deadline. This 180 s
    # process-group fallback is only for a frozen Node process; Chromium may be
    # detached and therefore outside the group. Keep profiles inside the disposable
    # copy so a forced stop cannot leave browser temp data behind.
    temp = app / ".browser-tmp"
    temp.mkdir()
    env = dict(os.environ, TMPDIR=str(temp), TMP=str(temp), TEMP=str(temp))
    proc = subprocess.Popen(command, cwd=app, env=env, start_new_session=True)
    code = None
    timed_out = False
    try:
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
    finally:
        try:
            if proc.poll() is None or group_exists(proc.pid):
                stop_group(proc, grace)
            if code is None:
                code = proc.returncode
        finally:
            shutil.rmtree(temp, ignore_errors=True)
    require(not timed_out, "browser probe timed out")
    require(code == 0, "browser probe failed")


def probe(app, binary, asset=None, browser=False):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    command = [binary, "serve", "--host", "127.0.0.1", "--port", str(port)]
    # Use a closed port and a clean environment. This is a database-free probe.
    env = dict(APP_ENV="testing", APP_URL=f"http://127.0.0.1:{port}", SESSION_DRIVER="memory",
               CACHE_STORE="memory", WORKFLOW_STORE="memory", FEATURE_STORE="memory",
               BROADCAST_CONNECTION="discard", QUEUE_CONNECTION="sync", INERTIA_SSR="false",
               OTEL_SDK_DISABLED="true", DATABASE_URL="postgres://probe@127.0.0.1:1/probe?sslmode=disable")
    marker = "invalid-probe-test-value"
    # The first execution of a freshly built binary can be delayed by macOS
    # provenance scanning (observed 1.8-37.9 s), so use a generous boot window.
    bad = subprocess.run(command, cwd=app, env=dict(env, APP_KEY=marker),
                         timeout=60, capture_output=True)
    output = bad.stdout + bad.stderr
    require(bad.returncode != 0 and b"encryption key" in output and marker.encode() not in output,
            "invalid key was accepted, echoed or failed for an unexpected reason")
    env["APP_KEY"] = "base64:" + base64.b64encode(secrets.token_bytes(32)).decode()
    proc = subprocess.Popen(command, cwd=app, env=env, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)

    def get(path, expected=200, **headers):
        client = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            client.request("GET", path, headers=headers)
            response = client.getresponse()
            body = response.read()
            require(response.status == expected, f"{path} returned {response.status}")
            return body
        finally:
            client.close()

    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            require(proc.poll() is None, "server exited during boot")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1):
                    break
            except OSError:
                time.sleep(0.05)
        else:
            raise RuntimeError("server did not start")
        get("/up")
        require(json.loads(get("/api/version"))["laravel"] == "0.3.0", "unexpected framework")
        headers = {"X-Inertia": "true"}
        if asset:
            html = get("/")
            match = re.search(rb'<script data-page="[^"]+" type="application/json">(.*?)</script>', html, re.S)
            require(match, "missing initial page")
            version = json.loads(match.group(1))["version"]
            require(version, "missing asset version")
            get("/", 409, **headers, **{"X-Inertia-Version": "stale"})
            headers["X-Inertia-Version"] = version
        page = json.loads(get("/", **headers))
        require(page["component"] == "Welcome" and page["props"]["laravelVersion"] == "0.3.0",
                "unexpected Inertia page")
        get("/missing", 404, Accept="application/json")
        if asset:
            uri = "/build/" + asset
            require(uri.encode() in html, "Vue entry absent from HTML")
            require(get(uri) == (app / "public/build" / asset).read_bytes(), "wrong bundle")
        if browser:
            run_browser(app, ["node", "starter_browser.mjs", f"http://127.0.0.1:{port}", "0.3.0"])
        print("PASS", app.name, "invalid key rejection, health, version, Inertia, 404",
              "and Vue HTML and bundle" if asset else "",
              "and browser mount and navigation" if browser else "")
    finally:
        if proc.poll() is None:
            proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("archive", type=Path)
    cli.add_argument("--vue", action="store_true")
    cli.add_argument("--browser", action="store_true",
                     help="implies --vue; mount it in a system Chrome and follow Inertia links")
    args = cli.parse_args()
    if args.browser:
        args.vue = True
    require(hashlib.sha256(args.archive.read_bytes()).hexdigest() == SHA256, "archive hash mismatch")
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        with tarfile.open(args.archive) as archive:
            archive.extractall(root, filter="data")
        original = root / ("go-" + REVISION)
        binary = root / "starter"
        build(original, binary)
        probe(original, binary)
        if args.vue:
            app = shutil.copytree(original, root / "vue")
            asset = vue_build(app, browser=args.browser)
            build(app, binary)
            probe(app, binary, asset, browser=args.browser)


def browser_routes(source):
    # Two Inertia pages and one deliberately unresolved component for the browser check.
    require('route.Get("/", welcome.Show)' in source, "unexpected starter routes")
    source = source.replace('\t"go.laravel.com/config"',
                            '\t"go.laravel.com/config"\n\t"go.laravel.com/inertia"', 1)
    return source.replace(
        '\troute.Get("/", welcome.Show)\n',
        '\troute.Get("/", welcome.Show)\n'
        '\troute.Get("/probe", func(*web.Request) *web.Response {\n'
        '\t\treturn inertia.Render("Probe", inertia.Props{})\n'
        '\t})\n'
        '\troute.Get("/probe-broken", func(*web.Request) *web.Response {\n'
        '\t\treturn inertia.Render("MissingProbe", inertia.Props{})\n'
        '\t})\n',
        1)


def vue_build(app, browser=False):
    # Minimal manifest experiment, no edits to the repository's viewer prototype.
    deps = {"@inertiajs/vue3": "3.8.0", "@vitejs/plugin-vue": "6.1.1",
            "vite": "8.4.2", "vue": "3.5.47"}
    if browser:
        deps["playwright-core"] = "1.66.0"
    (app / "package.json").write_text(json.dumps(dict(private=True, type="module", dependencies=deps)))
    (app / "package-lock.json").unlink()
    (app / "vite.config.ts").write_text("""import vue from '@vitejs/plugin-vue'
export default {
  plugins: [vue()], base: '/build/', publicDir: false,
  build: { outDir: 'public/build', manifest: true, rollupOptions: { input: 'resources/js/probe.ts' } }
}
""")
    if browser:
        (app / "routes/web.go").write_text(browser_routes((app / "routes/web.go").read_text()))
        (app / "resources/js/probe.ts").write_text("""import { createApp, h } from 'vue'
import { createInertiaApp } from '@inertiajs/vue3'
import Welcome from './Welcome.vue'
import Probe from './Probe.vue'
const pages = { Welcome, Probe }
createInertiaApp({
  resolve: name => {
    const page = pages[name]
    if (!page) throw new Error('Unknown component: ' + name)
    return page
  },
  setup: ({ el, App, props, plugin }) =>
    createApp({ render: () => h(App, props) }).use(plugin).mount(el)
})
""")
        (app / "resources/js/Welcome.vue").write_text("""<script setup lang="ts">
import { Link } from '@inertiajs/vue3'
defineProps<{ laravelVersion: string }>()
</script>
<template>
  <main data-probe="welcome">
    <p data-probe-version>Laravel {{ laravelVersion }}</p>
    <Link href="/probe">Probe page</Link>
  </main>
</template>
""")
        (app / "resources/js/Probe.vue").write_text("""<script setup lang="ts">
import { Link } from '@inertiajs/vue3'
</script>
<template>
  <main data-probe="probe">
    <p>Probe page</p>
    <Link href="/">Welcome page</Link>
  </main>
</template>
""")
        shutil.copy(Path(__file__).with_name("starter_browser.mjs"), app / "starter_browser.mjs")
    else:
        (app / "resources/js/probe.ts").write_text("""import { createApp, h } from 'vue'
import { createInertiaApp } from '@inertiajs/vue3'
import Welcome from './Welcome.vue'
createInertiaApp({
  resolve: name => {
    if (name !== 'Welcome') throw new Error('Unexpected component')
    return Welcome
  },
  setup: ({ el, App, props, plugin }) =>
    createApp({ render: () => h(App, props) }).use(plugin).mount(el)
})
""")
        (app / "resources/js/Welcome.vue").write_text("""<script setup lang="ts">
defineProps<{ laravelVersion: string }>()
</script>
<template><main>Laravel {{ laravelVersion }}</main></template>
""")
    (app / "resources/views/app.html").write_text("""<!doctype html>
<html lang="en"><head>{{vite "resources/js/probe.ts"}}{{.Head}}</head><body>{{.Body}}</body></html>
""")
    subprocess.run(["npm", "install", "--ignore-scripts", "--no-audit", "--no-fund"],
                   cwd=app, check=True, timeout=180)
    subprocess.run([app / "node_modules/.bin/vite", "build"], cwd=app, check=True, timeout=90)
    manifest = json.loads((app / "public/build/.vite/manifest.json").read_text())
    return manifest["resources/js/probe.ts"]["file"]


if __name__ == "__main__":
    main()
