#!/usr/bin/env bash
# Make the public OpenTakeoff tree: the ONLY source of the open-source repository (RELEASING.md).
# Usage: scripts/public_build.sh [DIR]   (default: ../opentakeoff-public)
set -euo pipefail
cd "$(dirname "$0")/.."
OUT="${1:-../opentakeoff-public}"
python scripts/public_build.py check-classified
python scripts/public_build.py export "$OUT"
python scripts/public_build.py check-imports "$OUT"
python scripts/public_build.py check-clients "$OUT"
python scripts/public_build.py test "$OUT"
