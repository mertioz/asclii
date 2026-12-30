#!/bin/sh
set -eu
cd "$(dirname "$0")"
exec python3 -IB -c 'import sys; sys.path.insert(0, "src"); from asclii.linux_install import install; install()'
