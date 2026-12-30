#!/bin/bash
# Identités de cette installation, en dehors du dépôt et du disque amovible.
set -euo pipefail
umask 077
state="${XDG_DATA_HOME:-$HOME/.local/share}/asclii/mobile"
mkdir -p "$state"
cd "$state"
if [[ ! -f pc.key ]]; then
    openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 3650 \
      -subj '/CN=ASCLII Desktop' -addext 'extendedKeyUsage=clientAuth' -keyout pc.key -out pc.pem
fi
openssl x509 -in pc.pem -outform DER -out pc.der
for role in phone desktop; do
    if [[ ! -f "$role.token" ]]; then openssl rand -hex 32 | tr -d '\n' > "$role.token"; fi
    sha256sum "$role.token"
done
if [[ ! -f signing.p12 ]]; then
    openssl rand -hex 24 > signing.password
    "$HOME/.local/opt/android-studio/jbr/bin/keytool" -genkeypair -keystore signing.p12 \
       -storepass:file signing.password -alias asclii -keyalg RSA -keysize 3072 -validity 9000 \
       -dname 'CN=ASCLII Mobile'
fi
