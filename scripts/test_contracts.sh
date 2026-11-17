#!/usr/bin/env bash
# Run offline contract tests without unrelated pytest entry-point plugins.
set -euo pipefail
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
exec python -m pytest "$@"
