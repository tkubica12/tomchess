#!/usr/bin/env bash
# GitHub-hosted runners only. No registry credentials or external layer cache.
set -euo pipefail
version=$(cat VERSION)
python3 .github/scripts/check_version.py
notices=$(mktemp -d)
cp LICENSE "$notices/"
opts=(--platform linux/amd64 --build-context "notices=$notices"
      --label "org.opencontainers.image.source=$GITHUB_SERVER_URL/$GITHUB_REPOSITORY"
      --label "org.opencontainers.image.revision=$GITHUB_SHA"
      --label "org.opencontainers.image.version=$version"
      --label "org.opencontainers.image.licenses=AGPL-3.0-only")
api="ghcr.io/tkubica12/tomchess-api:$version"
web="ghcr.io/tkubica12/tomchess-web:$version"
docker build "${opts[@]}" --target standalone --build-arg "SOURCE_REVISION=$GITHUB_SHA" -t "$api" backend
docker build "${opts[@]}" -t "$web" frontend
docker save "$api" "$web" -o "$RUNNER_TEMP/images.tar"
python3 .github/scripts/check_layers.py "$RUNNER_TEMP/images.tar"
rm "$RUNNER_TEMP/images.tar"

export COMPOSE_PROJECT_NAME="local-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
trap 'docker compose logs api; docker compose down --volumes' EXIT
docker compose up -d --pull never --wait --wait-timeout 240
curl --retry 5 --retry-connrefused -fsS http://localhost:8080/ | grep -q 'id="root"'
python3 .github/scripts/play_local.py "$GITHUB_SHA"
docker compose down
docker compose up -d --pull never --wait --wait-timeout 120
curl --retry 5 --retry-connrefused -fsS http://localhost:8080/healthz
python3 .github/scripts/play_local.py "$GITHUB_SHA" --restored
docker compose logs api | grep 'verified cached weights'
