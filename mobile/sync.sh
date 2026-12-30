#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
test "$(adb get-state)" = device
bash mobile/build.sh
bash mobile/install-phone.sh
bash mobile/sync-pc.sh
