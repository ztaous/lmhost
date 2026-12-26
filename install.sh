#!/usr/bin/env bash
# Install or update the lmhost tool from this checkout.
set -euo pipefail
cd "$(dirname "$0")/src"
exec /usr/bin/python3 -s -m lmhost.install
