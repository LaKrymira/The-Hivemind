#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export COPYFILE_DISABLE=1
export MACOSX_DEPLOYMENT_TARGET=14.0
for required in Web/index.html Assets/SwarmStudio.icns Engine/Handbook/hivemind-supervisor/SKILL.md; do
    test -s "$required" || { echo "Missing $required" >&2; exit 1; }
done
/usr/bin/plutil -lint Info.plist
mkdir -p build
stage="$(mktemp -d "$PWD/build/.swarmstudio.XXXXXX")"
trap 'rm -rf "$stage"' EXIT
app="$stage/The Hivemind.app"
resources="$app/Contents/Resources"
mkdir -p "$app/Contents/MacOS" "$resources"
cp Info.plist "$app/Contents/"
python3 -B Tools/mac_assets.py "$resources"
binary="$app/Contents/MacOS/The Hivemind"
xcrun --sdk macosx swiftc -Osize -whole-module-optimization -Xlinker -dead_strip \
    -swift-version 5 -module-name SwarmStudio \
    -target "$(uname -m)-apple-macosx$MACOSX_DEPLOYMENT_TARGET" \
    -framework AppKit -framework WebKit -framework CoreServices Sources/*.swift \
    -o "$binary"
xcrun strip -x "$binary"
/usr/bin/codesign --force --sign - --timestamp=none "$app"
/usr/bin/codesign --verify --strict "$app"

# Leave the last good bundle in place until compilation and verification succeed.
target="$PWD/build/The Hivemind.app"
if [[ -e "$target" ]]; then mv "$target" "$stage/previous.app"; fi
if ! mv "$app" "$target"; then
    if [[ -d "$stage/previous.app" ]]; then mv "$stage/previous.app" "$target"; fi
    exit 1
fi
printf '%s\n' "$target"
