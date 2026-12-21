#!/usr/bin/env bash
# Build a multi-arch image (amd64 + arm64) and push it to Docker Hub.
#   docker login            # once
#   scripts/publish.sh      # tags: <version> and latest
set -euo pipefail
cd "$(dirname "$0")/.."

IMAGE="${IMAGE:-romeolazar/backup-orchestrator}"
VERSION="$(python3 -c "import re;print(re.search(r'\"(.+)\"', open('app/__init__.py').read()).group(1))")"
BUILDER="bo-builder"

docker buildx inspect "$BUILDER" >/dev/null 2>&1 || docker buildx create --name "$BUILDER" --driver docker-container >/dev/null
docker buildx build --builder "$BUILDER" \
  --platform linux/amd64,linux/arm64 \
  --label "org.opencontainers.image.version=$VERSION" \
  --label "org.opencontainers.image.source=https://github.com/romeolazar/backup-orchestrator" \
  --label "org.opencontainers.image.licenses=MIT" \
  -t "$IMAGE:$VERSION" -t "$IMAGE:latest" \
  --push .
echo "Pushed $IMAGE:$VERSION and $IMAGE:latest"
