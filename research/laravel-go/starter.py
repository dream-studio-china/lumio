"""Build a pinned, disposable Laravel Go starter and probe local HTTP responses."""
import argparse
import base64
import hashlib
import http.client
import json
from pathlib import Path
import re
import secrets
import shutil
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


def probe(app, binary, asset=None):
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
    bad = subprocess.run(command, cwd=app, env=dict(env, APP_KEY=marker),
                         timeout=8, capture_output=True)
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
        for _ in range(100):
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
        print("PASS", app.name, "invalid key rejection, health, version, Inertia, 404",
              "and Vue HTML and bundle" if asset else "")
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
    args = cli.parse_args()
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
            asset = vue_build(app)
            build(app, binary)
            probe(app, binary, asset)


def vue_build(app):
    # Minimal manifest experiment, no edits to the repository's viewer prototype.
    deps = {"@inertiajs/vue3": "3.8.0", "@vitejs/plugin-vue": "6.1.1",
            "vite": "8.4.2", "vue": "3.5.47"}
    (app / "package.json").write_text(json.dumps(dict(private=True, type="module", dependencies=deps)))
    (app / "package-lock.json").unlink()
    (app / "vite.config.ts").write_text("""import vue from '@vitejs/plugin-vue'
export default {
  plugins: [vue()], base: '/build/', publicDir: false,
  build: { outDir: 'public/build', manifest: true, rollupOptions: { input: 'resources/js/probe.ts' } }
}
""")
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
