#!/bin/sh
set -eu

here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/lumio-log-policy.XXXXXX")
base_ref='golang@sha256:69a66737734b5ce5a8fd0d5f4a6f2cfa052d4c5771d9617947b0603680551deb'
base_id='sha256:9f5b3f30f3c4d793dd26cdc22e3aee85695add86e3ff47577b78378054f13b68'
image_id=''

cleanup() {
	if [ -n "$image_id" ]; then
		if tags=$(docker image inspect --format '{{len .RepoTags}}' "$image_id" 2>/dev/null); then
			if [ "$tags" = "0" ]; then
				docker image rm -f "$image_id" >/dev/null 2>&1 || true
			fi
		fi
	fi
	rm -rf "$tmp"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

actual_id=$(docker image inspect --format '{{.Id}}' "$base_ref" 2>/dev/null || true)
if [ "$actual_id" != "$base_id" ]; then
	echo "pinned base image missing or mismatched: $base_ref" >&2
	echo "want $base_id, got ${actual_id:-missing}" >&2
	exit 1
fi
echo "pinned-base $actual_id"

cp "$here/logpolicy.go.tmpl" "$tmp/logpolicy.go"
cp "$here/logpolicy_test.go.tmpl" "$tmp/logpolicy_test.go"
cat >"$tmp/go.mod" <<'EOF'
module lumio.local/logpolicy

go 1.27.5
EOF
{
	printf 'FROM %s\n' "$base_ref"
	cat <<'EOF'
WORKDIR /work
ENV GOTOOLCHAIN=local \
    GOFLAGS=-mod=readonly \
    GOPROXY=off \
    CGO_ENABLED=0
COPY go.mod ./
COPY logpolicy.go logpolicy_test.go ./
RUN go version
RUN test "$(go env GOVERSION)" = "go1.27.5"
RUN test "$(go env GOOS)" = "linux"
RUN test -z "$(gofmt -l logpolicy.go logpolicy_test.go)"
RUN go vet ./...
RUN go test -run '^$' ./...
CMD ["go", "test", "-count=1", "-v", "./..."]
EOF
} >"$tmp/Dockerfile"

docker build --pull=false --no-cache --network=none --iidfile "$tmp/image-id" "$tmp"
image_id=$(cat "$tmp/image-id")
if [ -z "$image_id" ]; then
	echo "build did not produce an image id" >&2
	exit 1
fi

for run in 1 2 3; do
	echo "run $run"
	docker run --rm --network=none "$image_id"
done

echo "race run"
docker run --rm --network=none -e CGO_ENABLED=1 "$image_id" go test -race -count=1 -v ./...

echo "log-policy checks passed"
