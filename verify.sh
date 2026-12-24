#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p build
export PYTHONPATH="$PWD/Engine"
export PYTHONDONTWRITEBYTECODE=1
python3 -B -W error::ResourceWarning -m unittest discover -s Tests -p 'test_*.py'
if command -v node >/dev/null; then
  for file in Web/*.js; do node --check "$file"; done
fi
xcrun --sdk macosx swiftc -swift-version 5 -framework AppKit -framework WebKit \
  Tests/Render/main.swift -o build/render
python3 -B Tests/Render/fixture.py >build/fixture.json
python3 -B Tools/pack_web.py build/render.html
for pair in '780 575' '1100 710' '1360 830'; do
  read -r width height <<<"$pair"
  build/render build/fixture.json "build/interface-$width.png" "$width" "$height" Tests/Render/behavior.js
  build/render build/fixture.json "build/canvas-$width.png" "$width" "$height" Tests/Render/canvas.js
  build/render build/fixture.json "build/motion-$width.png" "$width" "$height" Tests/Render/motion.js
  build/render build/fixture.json "build/metrics-$width.png" "$width" "$height" Tests/Render/instruments.js
  build/render build/fixture.json "build/recovery-$width.png" "$width" "$height" Tests/Render/recovery.js
  for test in conversation single-room workspace handbook markdown live preferences sources control windows balance updates; do
    build/render build/fixture.json "build/$test-$width.png" "$width" "$height" "Tests/Render/$test.js"
  done
done
build/render build/fixture.json build/stream.png 1360 830 Tests/Render/stream.js
python3 -B Tests/Native/run.py
./build.sh
/usr/bin/codesign --verify --strict --deep "build/The Hivemind.app"
echo 'The Hivemind checks passed.'
