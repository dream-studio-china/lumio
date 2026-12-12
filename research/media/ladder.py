"""Synthetic, local-only HLS experiment. No external media inputs."""
import json
import math
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

LADDER = [(640, 360, 400), (854, 480, 750), (1280, 720, 1500), (1920, 1080, 3100)]
FPS, GOP = 25, 6
LOCAL = ["-protocol_whitelist", "file,crypto", "-allowed_extensions", "ALL"]


def run(folder, *args):
    result = subprocess.run(args, cwd=folder, capture_output=True, text=True)
    if result.returncode or result.stderr:
        raise RuntimeError(f"{folder.parent.name}/{folder.name}: {args[0]} exit {result.returncode}: {result.stderr}")
    return result.stdout


def encode(root):
    for duration, portrait in [(13, True), (121, False)]:
        for motion in ["high", "low"]:
            case = f"{duration}s-{motion}"
            for width, height, kbps in LADDER:
                folder = root / case / str(height)
                folder.mkdir(parents=True)
                (folder / "key.bin").write_bytes(secrets.token_bytes(16))
                (folder / "key.info").write_text("key.bin\nkey.bin\n")
                w, h = (height, width) if portrait else (width, height)
                size = "1080x1920" if portrait else "1920x1080"
                source = f"testsrc2=size={size}:rate={FPS}"
                if motion == "low":
                    source = f"testsrc2=size={size}:rate=1/150,fps={FPS},pad=iw+32:ih:16:0,crop=iw-32:ih:16+16*sin(t/4):0"
                start = time.monotonic()
                run(folder, "ffmpeg", "-nostdin", "-v", "error", "-xerror",
                    "-f", "lavfi", "-i", source,
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
                    "-t", str(duration), "-vf", f"scale={w}:{h},setsar=1",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                    "-maxrate", f"{kbps}k", "-bufsize", f"{kbps * 2}k",
                    "-g", str(GOP * FPS), "-sc_threshold", "0", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "96k", "-ac", "2",
                    "-hls_time", str(GOP), "-hls_playlist_type", "vod",
                    "-hls_flags", "independent_segments+periodic_rekey", "-hls_key_info_file", "key.info",
                    "-f", "hls", "vod.m3u8")
                seconds = round(time.monotonic() - start, 3)
                (folder / "stats.json").write_text(json.dumps([duration, w, h, seconds]))
                print(case, height, seconds, file=sys.stderr, flush=True)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def inventory(folder, duration):
    lines = (folder / "vod.m3u8").read_text().splitlines()
    require(lines[-1] == "#EXT-X-ENDLIST", "unfinished playlist")
    files = [line for line in lines if not line.startswith("#")]
    require(files == [f"vod{i}.ts" for i in range(math.ceil(duration / GOP))],
            "unexpected segment list")
    total = 0
    for i, name in enumerate(files):
        pos = lines.index(name)
        key = f'#EXT-X-KEY:METHOD=AES-128,URI="key.bin",IV=0x{i:032x}'
        length = min(GOP, duration - i * GOP)
        require(lines[pos-2:pos] == [key, f"#EXTINF:{length:.6f},"], "invalid IV or duration")
        size = (folder / name).stat().st_size
        require(size and size % 16 == 0, "invalid ciphertext length")
        total += size
    return files, total


def inspect(folder):
    duration, w, h, seconds = json.loads((folder / "stats.json").read_text())
    files, total = inventory(folder, duration)
    playlist = (folder / "vod.m3u8").read_text().splitlines()
    origin = None
    audio = []
    for i, name in enumerate(files):
        pos = playlist.index(name)
        single = playlist[:6] + playlist[pos-2:pos+1] + ["#EXT-X-ENDLIST"]
        (folder / "single.m3u8").write_text("\n".join(single) + "\n")
        data = json.loads(run(folder, "ffprobe", "-v", "error", *LOCAL,
                              "-show_entries", "stream=codec_name,width,height,sample_rate,channels:"
                              "packet=stream_index,pts_time,flags", "-of", "json", "single.m3u8"))
        video, sound = data["streams"]
        require((video["codec_name"], video["width"], video["height"]) == ("h264", w, h),
                "unexpected video")
        require((sound["codec_name"], sound["sample_rate"], sound["channels"]) == ("aac", "48000", 2),
                "unexpected audio")
        frames = [p for p in data["packets"] if p["stream_index"] == 0]
        samples = [float(p["pts_time"]) for p in data["packets"] if p["stream_index"] == 1]
        require(samples and "K" in frames[0]["flags"], "missing audio or opening keyframe")
        audio.extend(samples)
        times = sorted(float(p["pts_time"]) for p in frames)
        if origin is None:
            origin = times[0]
        require(len(times) == min(GOP, duration - i * GOP) * FPS, "wrong frame count")
        require(all(abs(t - origin - i * GOP - j / FPS) < 0.0001 for j, t in enumerate(times)),
                "video timeline discontinuity")
    require(abs(audio[0] - origin) < 0.05 and abs(audio[-1] + 1024/48000 - origin - duration) < 0.05,
            "audio duration mismatch")
    require(all(abs(b - a - 1024/48000) < 0.0001 for a, b in zip(audio, audio[1:])),
            "audio timeline discontinuity")
    run(folder, "ffmpeg", "-nostdin", "-v", "error", "-xerror", *LOCAL,
        "-i", "vod.m3u8", "-map", "0:v", "-map", "0:a", "-f", "null", "-")
    missing = folder / files[1]
    hidden = folder / "withheld"
    missing.rename(hidden)
    try:
        inventory(folder, duration)
    except FileNotFoundError as error:
        require(Path(error.filename) == missing, "unexpected missing object")
    else:
        raise ValueError("accepted missing segment")
    finally:
        hidden.rename(missing)
    return dict(case=folder.parent.name, resolution=f"{w}x{h}", encode_seconds=seconds,
                segments=len(files), start_pts=origin, segment_bytes=total,
                playlist_bytes=(folder / "vod.m3u8").stat().st_size)


def report(root):
    rows = []
    for case in sorted(root.iterdir()):
        group = [inspect(case / str(height)) for _, height, _ in LADDER]
        require(len({row["start_pts"] for row in group}) == 1, "misaligned renditions")
        rows.extend(group)
    require(len(rows) == 16, "incomplete matrix")
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        encode(root)
        report(root)
