"""Appairage initial sur un seul appareil ADB, sans clé privée dans l'APK."""

import base64
import json
import os
import ssl
import subprocess
import sys
import time
from pathlib import Path

os.umask(0o077)
base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "asclii/mobile"
package = "com.mertioz.asclii"
folder = f"/sdcard/Android/data/{package}/files"


def adb(*args, data=None):
    return subprocess.run(["adb", *args], input=data, stdout=subprocess.PIPE, check=True).stdout


if adb("get-state").strip() != b"device":
    raise SystemExit("Un seul téléphone autorisé doit être connecté.")
adb("shell", "am", "start", "-n", package + "/.MainActivity")
for _ in range(20):
    time.sleep(0.5)
    cert = adb("exec-out", "cat", folder + "/phone.der")
    if cert.startswith(b"0") and len(cert) > 200:
        break
else:
    raise SystemExit("Certificat du téléphone indisponible.")
ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(cadata=cert)
target = base / "phone.der"
if target.exists() and target.read_bytes() != cert:
    raise SystemExit("Un autre téléphone est inscrit. Révoque-le avant de le remplacer.")
if not target.exists() or "--retry" in sys.argv:
    config = {
        "pc": base64.b64encode((base / "pc.der").read_bytes()).decode(),
        "token": (base / "phone.token").read_text().strip(),
        "relay": (base / "relay.host").read_text().strip(),
    }
    encoded = json.dumps(config).encode()
    adb("shell", "am", "force-stop", package)
    adb("shell", "-T", f"cat > {folder}/pair.json", data=encoded)
    if adb("exec-out", "cat", folder + "/pair.json") != encoded:
        raise SystemExit("Transfert d’appairage incomplet.")
    target.write_bytes(cert)
    adb("shell", "am", "start", "-n", package + "/.MainActivity")
    print("Certificats publics échangés.")
else:
    print("Téléphone déjà associé.")
