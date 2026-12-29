#!/bin/bash
set -euo pipefail
# Opt in to persistent screenshots only. Keep each run separate, even if the
# chosen directory already contains previews or belongs to another run.
screenshots=
if [[ -n "${SWARM_SCREENSHOTS_DIR:-}" ]]; then
  parent="$SWARM_SCREENSHOTS_DIR"
  [[ "$parent" == /* ]] || parent="$PWD/$parent"
  mkdir -p "$parent"
  screenshots="$(/usr/bin/mktemp -d "$parent/hivemind.XXXXXXXX")"
  printf 'WebKit screenshots: %s\n' "$screenshots"
fi
cd "$(dirname "$0")"

# Keep the native check's nested Unix socket path short on macOS.
scratch="$(/usr/bin/mktemp -d /tmp/hivemind-verify.XXXXXXXX)"
readonly scratch
child=
cleanup() {
  trap '' HUP INT TERM
  if [[ -n "$child" ]]; then
    kill "$child" 2>/dev/null || true
    wait "$child" 2>/dev/null || true
  fi
  /bin/rm -R -- "$scratch" </dev/null
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

# A foreground command can defer bash's signal traps until it finishes.
check() {
  local status=0
  TMPDIR="$scratch" "$@" &
  child=$!
  wait "$child" || status=$?
  child=
  return "$status"
}

export PYTHONPATH="$PWD/Engine"
export PYTHONDONTWRITEBYTECODE=1
check python3 -B -W error::ResourceWarning -m unittest discover -s Tests -p 'test_*.py'
if command -v node >/dev/null; then
  for file in Web/*.js; do check node --check "$file"; done
fi
check xcrun --sdk macosx swiftc -swift-version 5 -framework AppKit -framework WebKit \
  Tests/Render/main.swift -o "$scratch/render"
check python3 -B Tests/Render/fixture.py >"$scratch/fixture.json"
check python3 -B -W error::ResourceWarning Tests/Render/desktop_routes.py >"$scratch/desktop_routes.json"
check python3 -B Tools/pack_web.py "$scratch/render.html"
render() {
  local output=- fixture="${5:-fixture}"
  if [[ -n "$screenshots" ]]; then output="$screenshots/${4:-$1-$2}.png"; fi
  printf 'WebKit %s %sx%s\n' "$1" "$2" "$3"
  check "$scratch/render" "$scratch/$fixture.json" "$output" "$2" "$3" "Tests/Render/$1.js"
}
for pair in '780 575' '1100 710' '1360 830'; do
  read -r width height <<<"$pair"
  render behavior "$width" "$height" "interface-$width"
  render canvas "$width" "$height"
  render motion "$width" "$height"
  render desktop_routes "$width" "$height" "" desktop_routes
  render instruments "$width" "$height" "metrics-$width"
  for test in recovery conversation single-room workspace handbook novice_review markdown live preferences sources control windows balance updates workload keyboard_access draft_care images image_send image_receipts dispatch_defaults project_dispatch first_dispatch connection_test connection_repair connection_entry desktop_setup cage_ready team_canvas new_user history local_setup approval activity rates router budget performance_guard; do
    render "$test" "$width" "$height"
  done
done
render stream 1360 830 stream
render efficiency 1360 830
SWARM_VERIFY_DIR="$scratch" check python3 -B Tests/Native/run.py
./build.sh
/usr/bin/codesign --verify --strict --deep "build/The Hivemind.app"
echo 'The Hivemind checks passed.'
