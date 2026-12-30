#!/bin/bash
# Installer la version du dépôt sur le compte Linux, sans toucher aux sessions.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
prefix="$HOME/.local/opt/asclii"
test -x "$HOME/.local/bin/asclii" || { echo "Lance d’abord sh install-linux.sh"; exit 1; }
version=$(python3 -IB -c 'import tomllib;print(tomllib.load(open("pyproject.toml","rb"))["project"]["version"])')
venv="$prefix/versions/$version/venv"
out="$PWD/.asclii/mobile"
export TMPDIR="$out/tmp" XDG_CACHE_HOME="$out/cache" PIP_DISABLE_PIP_VERSION_CHECK=1
mkdir -p "$TMPDIR" "$out/cache" "$out/home"
stage=$(mktemp -d "$out/pkg.XXXXXX")
mkdir -p "$stage/src"
cp -r src/asclii "$stage/src/"
cp pyproject.toml README.md LICENSE "$stage/"
exec 8>"$prefix/update.lock"; flock -x 8
active=$(cat "$prefix/current.txt")
test "$(printf '%s\n%s\n' "$active" "$version" | sort -V | tail -1)" = "$version" || { echo "Version installée plus récente";exit 1; }
if [[ ! -x "$venv/bin/python" ]]; then python3 -IB -m venv "$venv"; fi
HOME="$out/home" "$venv/bin/python" -IB -m pip install --no-input --no-cache-dir "$stage" > "$out/pc-install.log" 2>&1 || { tail -20 "$out/pc-install.log";exit 1; }
"$venv/bin/python" -IB -m asclii --verify-install
"$venv/bin/python" -IB -c 'import asclii.mobile_link'
printf '%s\n' "$version" > "$prefix/current.next"
mv -T "$prefix/current.next" "$prefix/current.txt"
flock -u 8
mkdir -p "$HOME/.config/systemd/user"
install -m 600 mobile/asclii-mobile.service "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable asclii-mobile.service
systemctl --user restart asclii-mobile.service
