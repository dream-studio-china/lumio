#!/bin/sh
# Run inside the pinned golang:1.27.5 Linux arm64 build container.
set -eu

: "${REVISION:?REVISION is required}"
: "${SHA256:?SHA256 is required}"

go version

curl -fsSL --retry 3 --retry-delay 1 \
  "https://codeload.github.com/laravel/go/tar.gz/${REVISION}" \
  -o /work/starter.tar.gz
printf '%s  %s\n' "${SHA256}" /work/starter.tar.gz | sha256sum -c -

rm -rf /work/app /work/appbin
mkdir -p /work/app
tar -xzf /work/starter.tar.gz -C /work/app --strip-components=1
rm -f /work/app/.env
cp /probe/bootstrap_app.go.tmpl /work/app/bootstrap/app.go

cd /work/app
go mod verify
CGO_ENABLED=0 go build -mod=readonly -trimpath -o /work/appbin .

printf '\n== linked application packages ==\n'
go list -deps . | grep '^app/' | sort

if go list -deps . | grep -qx 'go.laravel.com/db/postgres'; then
  echo 'unexpected linked database driver: go.laravel.com/db/postgres' >&2
  exit 1
fi

cp /probe/strict_main.go.tmpl /work/app/main.go
CGO_ENABLED=0 go build -mod=readonly -trimpath -o /work/strictapp .

printf '\n== strict linked application packages ==\n'
go list -deps . | grep '^app/' | sort || echo '  main only'

if go list -deps . | grep -qx 'go.laravel.com/db/postgres'; then
  echo 'unexpected linked database driver in strict build: go.laravel.com/db/postgres' >&2
  exit 1
fi

printf '\n== binary metadata ==\n'
go version -m /work/appbin | sed -n '1,12p'
printf 'framework='
go list -m go.laravel.com
