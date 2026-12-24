#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export COPYFILE_DISABLE=1
export MACOSX_DEPLOYMENT_TARGET=14.0
test -s Web/index.html || { echo 'Missing Web/index.html' >&2; exit 1; }
/usr/bin/plutil -lint Info.plist
mkdir -p build
stage="$(mktemp -d "$PWD/build/.swarmstudio.XXXXXX")"
trap 'rm -rf "$stage"' EXIT
app="$stage/The Hivemind.app"
resources="$app/Contents/Resources"
mkdir -p "$app/Contents/MacOS" "$resources"
xcrun --sdk macosx swiftc -O -swift-version 5 -module-name SwarmStudio \
    -target "$(uname -m)-apple-macosx$MACOSX_DEPLOYMENT_TARGET" \
    -framework AppKit -framework WebKit -framework CoreServices Sources/*.swift \
    -o "$app/Contents/MacOS/The Hivemind"
cp Info.plist "$app/Contents/"
python3 -B Tools/pack_web.py "$resources/Web/index.html"
mkdir -p "$resources/Engine/adapters" "$resources/Engine/CagePlugin"
cp Engine/*.py "$resources/Engine/"
cp -R Engine/Handbook "$resources/Engine/"
cp Engine/adapters/*.py "$resources/Engine/adapters/"
cp Engine/CagePlugin/{plugin.json,server.py} "$resources/Engine/CagePlugin/"
python3 -c 'import sys; assert sys.version_info >= (3,11); print(sys.executable)' > "$resources/python.txt"
if [[ -f Assets/SwarmStudio.icns ]]; then
    cp Assets/SwarmStudio.icns "$resources/"
fi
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
