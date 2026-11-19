#!/usr/bin/env bash
# Copy the shared bridge (agent_core.py, envelope.py, protocol.py, kafka_ros2_bridge.py) from the
# pipeline repo into bridge/, so the robots only need this repo.
#
#   ./sync_bridge.sh [path/to/kafka-ws-communication-pipeline]   (default: ../kafka-ws-communication-pipeline)
#
# bridge/VERSION records the source commit (or "uncommitted") and the file hashes;
# the wrappers print it on start, so you can see which core a robot runs.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$(cd "${1:-$HERE/../kafka-ws-communication-pipeline}" && pwd)/ros2-bridge"
DST="$HERE/bridge"
FILES=(agent_core.py envelope.py protocol.py kafka_ros2_bridge.py requirements.txt)

[ -f "$SRC/agent_core.py" ] || { echo "No shared bridge in $SRC" >&2; exit 1; }
mkdir -p "$DST"
for f in "${FILES[@]}"; do
  cp "$SRC/$f" "$DST/$f"
done

commit="$(git -C "$SRC" rev-parse --short HEAD 2>/dev/null || echo unknown)"
if [ -n "$(git -C "$SRC" status --porcelain -- . 2>/dev/null)" ]; then
  commit="$commit+uncommitted"
fi
{
  echo "source: kafka-ws-communication-pipeline/ros2-bridge @ $commit"
  echo "synced: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  (cd "$DST" && sha256sum "${FILES[@]}" 2>/dev/null || shasum -a 256 "${FILES[@]}")
} > "$DST/VERSION"
echo "Synced ${FILES[*]} -> $DST ($commit)"
