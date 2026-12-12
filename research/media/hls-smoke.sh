#!/bin/sh
# Local synthetic fixture only. No production media or persistent keys.
set -eu
umask 077
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
openssl rand -out key.bin 16
printf 'key.bin\nkey.bin\n' > key.info
ffmpeg -v error -f lavfi -i testsrc2=size=640x360:rate=25 -f lavfi -i sine=frequency=440 \
  -t 18 -c:v libx264 -preset veryfast -g 150 -sc_threshold 0 -c:a aac \
  -hls_time 6 -hls_flags independent_segments+periodic_rekey -hls_playlist_type vod -hls_key_info_file key.info -f hls vod.m3u8
for index in 0 1 2; do
  iv=$(printf '%032x' "$index")
  grep -Fxq "#EXT-X-KEY:METHOD=AES-128,URI=\"key.bin\",IV=0x$iv" vod.m3u8
done
test "$(grep -c '^#EXTINF:6\.000000,' vod.m3u8)" = 3
decode() {
  ffmpeg -nostdin -v error -xerror -protocol_whitelist file,crypto -allowed_extensions ALL \
    -i vod.m3u8 -map 0:v -map 0:a -progress pipe:1 -f null -
}
decode > progress
grep -qx 'frame=450' progress
rm key.bin
if decode > missing 2>&1; then echo 'Unexpected decode without key' >&2; exit 1; fi
grep -i 'key.bin' missing >/dev/null
echo 'PASS: 3 x 6s AES-128 HLS, decoded 450 frames, missing key rejected'
