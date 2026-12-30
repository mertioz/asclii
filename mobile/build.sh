#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
state="${XDG_DATA_HOME:-$HOME/.local/share}/asclii/mobile"
export JAVA_HOME="${JAVA_HOME:-$HOME/.local/opt/android-studio/jbr}"
sdk="${ANDROID_HOME:-$HOME/Android/Sdk}"
export PATH="$JAVA_HOME/bin:$sdk/build-tools/37.0.0:$PATH"
lib="$sdk/platforms/android-37.0/android.jar"
src="$PWD/mobile/android"
out="$PWD/.asclii/mobile"
export TMPDIR="$out/tmp" XDG_CACHE_HOME="$out/cache" ANDROID_USER_HOME="$out/android-user"
export PYTHONDONTWRITEBYTECODE=1
mkdir -p "$out"/{tmp,cache,android-user,jars,assets}
export HOME="$out/home"
mkdir -p "$HOME"
dependency() {
    local target="$out/jars/${1##*/}"
    if [[ ! -f "$target" ]]; then
        curl -q --proto '=https' --retry 2 -fsS "https://repo.maven.apache.org/maven2/$1" -o "$target"
    fi
    echo "$2  $target" | sha256sum --check --quiet
}
dependency org/java-websocket/Java-WebSocket/1.6.1/Java-WebSocket-1.6.1.jar 4ad9ff6bb4d6910488a71b08d2a02545852ac327c37a38844f525f9e0332b6d5
dependency org/slf4j/slf4j-api/2.0.20/slf4j-api-2.0.20.jar 7e1446499b359675d8aabe6af2de86b85e72ae8a2a932c0b40d0e5ba57097439
dependency org/slf4j/slf4j-nop/2.0.20/slf4j-nop-2.0.20.jar 6522080396fb339e99bae40d329a06d18d3190dc864020ac4ca943519d0fd85b
stamp=$(sha256sum mobile/frames.py src/asclii/{garden.py,motion.py,palette.py,lys.art} | sha256sum)
if [[ ! -f "$out/frames.stamp" || $(cat "$out/frames.stamp") != "$stamp" ]]; then
    python3 mobile/frames.py "$out/assets"
    echo "$stamp" > "$out/frames.stamp"
fi
cp mobile/Java-WebSocket.LICENSE "$out/assets/"
cp LICENSE "$out/assets/ASCLII.LICENSE"
unzip -p "$out/jars/slf4j-api-2.0.20.jar" META-INF/LICENSE.txt > "$out/assets/SLF4J.LICENSE"
work=$(mktemp -d "$out/build.XXXXXX")
cd "$work"
mkdir classes dex
aapt2 compile --dir "$src/res" -o res.zip
aapt2 link -I "$lib" --manifest "$src/AndroidManifest.xml" -A "$out/assets" -o unsigned.apk res.zip
javac --release 17 -encoding UTF-8 -cp "$lib:$out/jars/*" -d classes "$src"/src/com/mertioz/asclii/*.java
jar cf classes.jar -C classes .
d8 --min-api 30 --lib "$lib" --output dex classes.jar "$out"/jars/*.jar
jar uf unsigned.apk -C dex classes.dex
unzip -q "$out/jars/slf4j-nop-2.0.20.jar" META-INF/services/org.slf4j.spi.SLF4JServiceProvider
jar uf unsigned.apk META-INF/services/org.slf4j.spi.SLF4JServiceProvider
zipalign -f -p 4 unsigned.apk aligned.apk
apksigner sign --ks "$state/signing.p12" --ks-pass "file:$state/signing.password" --out "$out/asclii.apk" aligned.apk
apksigner verify --verbose "$out/asclii.apk"
