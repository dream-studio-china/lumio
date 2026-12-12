"""Single-node synthetic HLS playback experiment. Never serve real content."""
import http.client
import secrets
import subprocess
import tempfile
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PREFIX = "/video/1/v1/"
TTL = 30


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def generate(root):
    (root / "key.bin").write_bytes(secrets.token_bytes(16))
    (root / "key.info").write_text("key.bin\nkey.bin\n")
    subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
        "testsrc2=size=640x360:rate=25", "-f", "lavfi", "-i", "sine=frequency=440",
        "-t", "18", "-c:v", "libx264", "-preset", "veryfast", "-g", "150",
        "-sc_threshold", "0", "-c:a", "aac", "-hls_time", "6", "-hls_flags",
        "independent_segments+periodic_rekey", "-hls_playlist_type", "vod",
        "-hls_key_info_file", "key.info", "-f", "hls", "vod.m3u8"
    ], cwd=root, check=True, timeout=30)
    playlist = (root / "vod.m3u8").read_text()
    for i in range(3):
        check(f'METHOD=AES-128,URI="key.bin",IV=0x{i:032x}' in playlist, "bad key tag")


class Edge:
    def __init__(self, root):
        self.root = root
        prefixes = (PREFIX, "/video/2/v1/", "/video/1/v2/", "/preview/1/v1/")
        names = ("vod.m3u8", "key.bin", "vod0.ts", "vod1.ts", "vod2.ts")
        self.routes = {prefix + name: name for prefix in prefixes for name in names}
        self.lock = threading.Lock()
        self.sessions = {}
        self.allowed = {"A", "B", "race"}
        self.cache = {}
        self.counts = Counter()
        self.live = True
        self.now = 0

    def issue(self, account, previous=None):
        # One active slot per account. The test harness supplies trusted identity.
        with self.lock:
            if not self.live or account not in self.allowed:
                return None
            active = self.sessions.get(account)
            current = active and self.now < active[1]
            if previous is None:
                if current:
                    return None
            elif not current or active[0] != previous:
                return None
            cookie = "view=" + secrets.token_hex(24)
            self.sessions[account] = (cookie, self.now + TTL, PREFIX)
            return cookie

    def read(self, path, cookie):
        with self.lock:
            name = self.routes.get(path)
            valid = any(account in self.allowed and token == cookie and self.now < expiry
                        and path.startswith(scope)
                        for account, (token, expiry, scope) in self.sessions.items())
            if not self.live or not valid or name is None:
                self.counts["denied"] += 1
                return 403, "text/plain", b""
            if name.endswith(".ts"):
                self.counts["lookups"] += 1
                if path not in self.cache:
                    self.cache[path] = (self.root / name).read_bytes()
                    self.counts["miss"] += 1
                else:
                    self.counts["hit"] += 1
                return 200, "video/mp2t", self.cache[path]
            if name == "key.bin":
                self.counts["key_reads"] += 1
                return 200, "application/octet-stream", (self.root / name).read_bytes()
            self.counts["playlist_reads"] += 1
            return 200, "application/vnd.apple.mpegurl", (self.root / name).read_bytes()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        cookies = self.headers.get_all("Cookie", [])
        credential = cookies[0] if len(cookies) == 1 else None
        code, mime, body = self.server.edge.read(self.path, credential)
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def exercise(server):
    edge = server.edge
    host, port = server.server_address

    def get(cookie, name, status=200, prefix=PREFIX):
        connection = http.client.HTTPConnection(host, port, timeout=4)
        try:
            connection.request("GET", prefix + name, headers={"Cookie": cookie} if cookie else {})
            response = connection.getresponse()
            body = response.read()
            check(response.status == status, f"expected {status}, received {response.status}")
            check(response.getheader("Cache-Control") == "private, no-store", "cache policy")
            check(bool(body) == (status == 200), "unexpected body")
            return body
        finally:
            connection.close()

    def blocked(cookie):
        before = edge.counts.copy()
        for name in ("vod.m3u8", "vod0.ts", "key.bin"):
            get(cookie, name, 403)
        check(edge.counts == before + Counter(denied=3), "denial touched cache or origin")

    def decode(cookie):
        # Synthetic loopback tokens only. FFmpeg can expose arguments locally.
        try:
            result = subprocess.run([
                "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-headers", f"Cookie: {cookie}\r\n",
                "-protocol_whitelist", "http,tcp,crypto", "-i",
                f"http://{host}:{port}{PREFIX}vod.m3u8", "-map", "0:v", "-map", "0:a",
                "-progress", "pipe:1", "-f", "null", "-"
            ], capture_output=True, timeout=25)
        except subprocess.TimeoutExpired:
            raise AssertionError("authenticated decode timed out") from None
        check(result.returncode == 0 and b"frame=450" in result.stdout.splitlines(),
              "authenticated decode failed")

    a, b = edge.issue("A"), edge.issue("B")
    check(a and b and a != b and edge.issue("outsider") is None, "invalid issuance")
    blocked(None)
    blocked("view=invalid")
    decode(a)
    check(edge.counts["miss"] == 3 and edge.counts["hit"] == 0, "cold reads")
    blocked(None)
    blocked("view=invalid")
    keys = edge.counts["key_reads"]
    decode(b)
    check(edge.counts["miss"] == 3 and edge.counts["hit"] == 3, "warm reuse")
    check(keys > 0 and edge.counts["key_reads"] > keys, "key was shared")
    check(len(edge.cache) == 3 and all(p.endswith(".ts") for p in edge.cache), "cache contents")
    print("PASS cold A and warm B: 450 frames each, 3 misses then 3 hits, separate key reads")

    before = edge.counts.copy()
    for prefix in ("/video/2/v1/", "/video/1/v2/", "/preview/1/v1/"):
        for name in ("vod.m3u8", "vod0.ts", "key.bin"):
            get(a, name, 403, prefix)
    for path in ("../v2/vod0.ts", "../../2/v1/vod0.ts", "%76od0.ts", "vod0.ts?x=1",
                 "../preview/vod0.ts", "key.info"):
        get(a, path, 403)
    check(edge.counts == before + Counter(denied=15), "unscoped access")
    edge.now = 29
    renewed = edge.issue("A", a)
    check(renewed and renewed != a and edge.issue("A", a) is None, "renewal replay")
    blocked(a)
    edge.now = 30
    blocked(b)
    check(edge.issue("B", b) is None, "expired renewal")
    get(renewed, "vod.m3u8")
    get(renewed, "key.bin")
    get(renewed, "vod2.ts")
    get(renewed, "vod0.ts")
    edge.allowed.remove("A")
    blocked(renewed)
    check(edge.issue("A", renewed) is None, "revoked renewal")
    print("PASS scope, renewal at t=29, expiry at t=30, seek requests and entitlement removal")

    barrier = threading.Barrier(8, timeout=5)

    def compete(_):
        barrier.wait()
        return edge.issue("race")

    with ThreadPoolExecutor(max_workers=8) as pool:
        winners = list(filter(None, pool.map(compete, range(8))))
    check(len(winners) == 1, "last slot race")
    token = winners[0]
    edge.now = 31
    buffered = get(token, "vod0.ts")
    edge.live = False
    blocked(token)
    check(edge.issue("race", token) is None and edge.issue("B") is None, "withdrawal")
    check(buffered and len(edge.cache) == 3, "lost previously delivered bytes")
    print("PASS 1/8 contenders, t=31 last success and withdrawal, next request denied at t=31")
    check(edge.counts == Counter(denied=39, playlist_reads=3, key_reads=3,
                                 lookups=9, miss=3, hit=6), "unexpected access totals")
    print(dict(edge.counts))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        generate(root)
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            server.edge = Edge(root)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                exercise(server)
            finally:
                server.shutdown()
                worker.join()
