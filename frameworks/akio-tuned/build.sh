#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
docker build -t httparena-akio-tuned --target tuned ../akio
