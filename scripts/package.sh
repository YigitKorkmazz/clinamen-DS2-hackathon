#!/usr/bin/env bash
# Build the linux/amd64 image and the two files the Marketplace upload needs:
#   dist/msairagent-0.1.0.tar   (docker save)
#   dist/msairagent-chart.zip   (the chart folder)
# Usage: scripts/package.sh [tag]
set -euo pipefail
cd "$(dirname "$0")/.."
TAG="${1:-0.1.0}"
mkdir -p dist
docker build --platform linux/amd64 -t "msairagent:${TAG}" .
docker save -o "dist/msairagent-${TAG}.tar" "msairagent:${TAG}"
(cd deploy/chart && rm -f ../../dist/msairagent-chart.zip && zip -r ../../dist/msairagent-chart.zip msairagent)
ls -lh dist
echo "Check that image.tag in deploy/chart/msairagent/templates/msairagentcomponent1.yaml is \"${TAG}\"."
