#!/bin/sh
# Host-side launcher for the isolated health-probe experiment.
# The build stage has outbound network access for the pinned archive and Go
# modules. The runtime stage has no network except its own loopback and no
# published ports. Container IDs live in private cidfiles; cleanup removes
# only those returned IDs.
set -eu
umask 077

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tag=golang:1.27.5
image=golang@sha256:69a66737734b5ce5a8fd0d5f4a6f2cfa052d4c5771d9617947b0603680551deb
revision=c1de98e0c183109697b4be41db58730b1b06f450
sha256=c73c3c70b243b4bd91997bdd4f6843f945fda2121398f9551c57a55c791e3f74

command -v docker >/dev/null 2>&1 || {
  echo 'docker is required' >&2
  exit 1
}

docker image inspect "$image" >/dev/null
server_arch=$(docker version --format '{{.Server.Os}}/{{.Server.Arch}}')
test "$server_arch" = 'linux/arm64' || {
  echo "docker server is $server_arch, want linux/arm64" >&2
  exit 1
}
arch=$(docker image inspect "$image" --format '{{.Os}}/{{.Architecture}}')
test "$arch" = 'linux/arm64' || {
  echo "image $image is $arch, want linux/arm64" >&2
  exit 1
}

work=$(mktemp -d "${TMPDIR:-/tmp}/lumio-health-probe.XXXXXX")
chmod 700 "$work"
build_cid="$work/build.cid"
run_cid="$work/run.cid"

cleanup() {
  for file in "$build_cid" "$run_cid"; do
    if [ -s "$file" ]; then
      id=$(cat "$file")
      case "$id" in
        *[!0-9a-f]*) continue ;;
      esac
      [ "${#id}" -eq 64 ] || continue
      docker rm -f "$id" >/dev/null 2>&1 || true
    fi
  done
  rm -rf "$work"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

echo "== host =="
docker version --format 'docker={{.Server.Version}} server={{.Server.Os}}/{{.Server.Arch}}'
echo "tag=$tag"
docker image inspect "$image" \
  --format 'image={{.Id}} digest={{index .RepoDigests 0}}'
echo "starter=$revision"
echo "starter_sha256=$sha256"
echo

docker run --rm --cidfile "$build_cid" --platform linux/arm64 \
  --network bridge --pull=never \
  -v "$work:/work" -v "$here:/probe:ro" \
  -e REVISION="$revision" -e SHA256="$sha256" \
  -e GOTOOLCHAIN=local \
  -w /work "$image" sh /probe/build.sh

echo
rc=0
docker run --rm --cidfile "$run_cid" --platform linux/arm64 \
  --network none --pull=never \
  --read-only --tmpfs /tmp --user 65534:65534 \
  --cap-drop=ALL --security-opt=no-new-privileges --pids-limit=128 \
  -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$work:/work:ro" -v "$here:/probe:ro" \
  -w /work/app "$image" sh -c '
    python3 /probe/probe.py --app /work/app --binary /work/appbin > /tmp/control.out 2>&1
    control=$?
    cat /tmp/control.out
    if [ "$control" -ne 1 ]; then
      printf "COMBINED unexpected control_exit=%s expected=1\n" "$control" >&2
      [ "$control" -eq 0 ] && exit 1
      exit "$control"
    fi
    expected_control="RESULT observation_failures=0 boundary_conflicts=4"
    count=$(grep -Fxc "$expected_control" /tmp/control.out)
    if [ "$count" -ne 1 ]; then
      printf "COMBINED unexpected control result count=%s\n" "$count" >&2
      exit 1
    fi

    python3 /probe/strict_probe.py --app /work/app --binary /work/strictapp > /tmp/strict.out 2>&1
    strict=$?
    cat /tmp/strict.out
    if [ "$strict" -ne 0 ]; then
      printf "COMBINED unexpected strict_exit=%s\n" "$strict" >&2
      exit "$strict"
    fi
    expected_strict="RESULT strict_observation_failures=0 residual_internal=4"
    count=$(grep -Fxc "$expected_strict" /tmp/strict.out)
    if [ "$count" -ne 1 ]; then
      printf "COMBINED unexpected strict result count=%s\n" "$count" >&2
      exit 1
    fi

    printf "COMBINED control_exit=1 strict_exit=0 expected=ok\n"
    exit 0
  ' || rc=$?
exit "$rc"
