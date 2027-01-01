"""Liaison sortante vers le téléphone inscrit, en Wi-Fi ou via un relais WebSocket."""

from __future__ import annotations

import hashlib
import ipaddress
import os
import re
import socket
import ssl
import subprocess
import threading
import time
from pathlib import Path

from websockets.sync.client import connect

from .mobile import MobileHost

BASE = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "asclii/mobile"
ACTIVE = threading.Lock()
HOST = MobileHost()


def context(base):
    pin = (base / "phone.der").read_bytes()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.check_hostname = False
    ctx.load_verify_locations(cadata=pin)
    ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    ctx.load_cert_chain(base / "pc.pem", base / "pc.key")
    return ctx, pin


def terminal(raw, tls, pin, mode):
    raw.settimeout(8)
    with tls.wrap_socket(raw) as stream:
        if stream.getpeercert(binary_form=True) != pin or not ACTIVE.acquire(blocking=False):
            return
        try:
            stream.settimeout(100)
            print(f"Téléphone authentifié · {mode}", flush=True)
            HOST.attach(stream, mode)
        finally:
            print("Téléphone déconnecté", flush=True)
            ACTIVE.release()


def wifi(tls, pin, name):
    # Le téléphone annonce un port éphémère. Aucun port entrant sur le PC.
    while True:
        try:
            seen = {}
            with subprocess.Popen(
                ["avahi-browse", "-pr", "_asclii._tcp"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            ) as proc:
                for line in proc.stdout:
                    row = line.strip().split(";")
                    if len(row) < 9 or row[0] != "=" or row[3] != name:
                        continue
                    try:
                        ip = ipaddress.ip_address(row[7])
                        port = int(row[8])
                    except ValueError:
                        continue
                    if ip.version != 4 or ACTIVE.locked():
                        continue
                    now = time.monotonic()
                    seen = {k: t for k, t in seen.items() if now - t < 8}
                    if (ip, port) in seen or len(seen) >= 4:
                        continue
                    seen[ip, port] = now
                    if not ip.is_private or ip.is_loopback or not 1024 <= port <= 65535:
                        continue
                    threading.Thread(target=local, args=(str(ip), port, tls, pin), daemon=True).start()
        except (OSError, ValueError):
            pass
        time.sleep(8)


def local(ip, port, tls, pin):
    try:
        with socket.create_connection((ip, port), timeout=4) as raw:
            raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            terminal(raw, tls, pin, "Wi-Fi")
    except (OSError, EOFError, ValueError):
        return


def forward(ws, pipe):
    def outbound():
        try:
            while chunk := pipe.recv(32768):
                ws.send(chunk)
        except Exception:
            pass
        finally:
            ws.close()

    threading.Thread(target=outbound, daemon=True).start()
    try:
        for chunk in ws:
            if not isinstance(chunk, bytes):
                break
            pipe.sendall(chunk)
    except Exception:
        pass
    finally:
        try:
            pipe.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        pipe.close()


def relay(tls, pin):
    host = (BASE / "relay.host").read_text().strip()
    if not re.fullmatch(r"[a-z0-9-]+\.[a-z0-9-]+\.workers\.dev", host):
        raise ValueError("Adresse de relais invalide")
    headers = {"Authorization": "Bearer " + (BASE / "desktop.token").read_text().strip()}
    delay = 1
    while True:
        try:
            with connect(
                "wss://" + host + "/desktop",
                additional_headers=headers,
                proxy=None,
                compression=None,
                close_timeout=2,
                max_size=65536,
                ping_interval=35,
            ) as ws:
                delay = 1
                print("Relais en attente", flush=True)
                if ws.recv() != "ready":
                    raise ValueError()
                raw, pipe = socket.socketpair()
                threading.Thread(target=forward, args=(ws, pipe), daemon=True).start()
                with raw:
                    terminal(raw, tls, pin, "Relais")
        except EOFError:
            pass
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            label = f"HTTP {status}" if status else type(exc).__name__
            print(f"Liaison interrompue · {label}", flush=True)
            delay = min(delay * 2, 60)
        time.sleep(delay)


def main():
    tls, pin = context(BASE)
    name = "asclii-" + hashlib.sha256((BASE / "pc.der").read_bytes()).hexdigest()[:16]
    threading.Thread(target=wifi, args=(tls, pin, name), daemon=True).start()
    relay(tls, pin)


if __name__ == "__main__":
    main()
