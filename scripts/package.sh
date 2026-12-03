#!/usr/bin/env bash
# Build a linux/amd64 image and a Marketplace chart with the same image tag.
# Usage: scripts/package.sh [tag]
set -euo pipefail
cd "$(dirname "$0")/.."
TAG="${1:-0.1.0}"
if [[ ! "$TAG" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$ ]]; then
  echo "Invalid Docker image tag: $TAG" >&2
  exit 2
fi
command -v zip >/dev/null || { echo "zip is required." >&2; exit 1; }
docker info >/dev/null 2>&1 || { echo "Docker is not running. Start Docker, then run this script again." >&2; exit 1; }

# Change only a temporary chart copy. Never copy .env or local credentials.
PACKAGE_STAGE="$(mktemp -d)"
trap 'rm -rf "$PACKAGE_STAGE"' EXIT
cp -R deploy/chart/msairagent "$PACKAGE_STAGE/msairagent"
awk -v tag="$TAG" '
  /^image:/ { in_image=1; print; next }
  /^[^[:space:]#]/ { in_image=0 }
  in_image && /^  name:/ { print "  name: msairagent"; next }
  in_image && /^  tag:/ { print "  tag: \"" tag "\""; found=1; next }
  { print }
  END { if (!found) exit 1 }
' \
  "$PACKAGE_STAGE/msairagent/values.yaml" > "$PACKAGE_STAGE/values.yaml"
mv "$PACKAGE_STAGE/values.yaml" "$PACKAGE_STAGE/msairagent/values.yaml"

mkdir -p dist
docker build --platform linux/amd64 -t "msairagent:${TAG}" .
docker save -o "dist/msairagent-${TAG}.tar" "msairagent:${TAG}"
PACKAGE_OUTPUT="$PWD/dist/msairagent-chart.zip"
rm -f "$PACKAGE_OUTPUT"
(cd "$PACKAGE_STAGE" && zip -qr "$PACKAGE_OUTPUT" msairagent)
ls -lh "dist/msairagent-${TAG}.tar" "$PACKAGE_OUTPUT"
echo "Packaged image and chart for msairagent:${TAG}. Supply deployment credentials privately."
