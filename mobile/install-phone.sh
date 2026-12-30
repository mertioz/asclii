#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
test "$(adb get-state)" = device
adb install --no-incremental -r -g .asclii/mobile/asclii.apk
python3 -B mobile/pair.py
