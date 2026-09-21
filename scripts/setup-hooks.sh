#!/usr/bin/env bash
# One-time: point git at the repo hooks in .githooks/.
set -euo pipefail
git config core.hooksPath .githooks
echo "hooks enabled (.githooks)"
