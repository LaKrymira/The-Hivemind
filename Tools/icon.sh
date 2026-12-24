#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p Assets
node -e 'const {beePixels,honeyInk}=require("./Web/bees.js");console.log(JSON.stringify({rows:beePixels(-1),colors:honeyInk}))' | swift Tools/Icon.swift
iconutil -c icns build/SwarmStudio.iconset -o Assets/SwarmStudio.icns
