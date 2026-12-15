"""Miniatures procédurales pour cellules de terminal. Aucune image à charger."""

from __future__ import annotations

from functools import lru_cache
from importlib.resources import files
from io import BytesIO
from math import cos, hypot, pi, sin, sqrt, tau
from zipfile import BadZipFile, ZipFile

from .common import Problem
from .palette import Palette, fold

OBJECTS = {
    "fleur": "Lys aux pétales nervurés",
    "noeud": "Nœud de trèfle en rotation",
    "saturne": "Globe et anneaux inclinés",
    "papillon": "Papillon de nuit en vol",
    "atome": "Orbites en précession",
    "onde": "Onde de la réponse",
    "helice": "Double hélice",
    "infini": "Ruban sans fin",
    "cristal": "Cristal à facettes",
}
PHASES = {"home": "Accueil", "think": "Réflexion", "speak": "Réponse", "tool": "Outils"}
SEQUENCES = {
    "home": ("fleur",),
    "think": ("saturne", "noeud", "papillon", "atome"),
    "speak": ("onde", "helice", "infini"),
    "tool": ("cristal",),
}
PHASE_NAMES = {
    "accueil": "home",
    "repos": "home",
    "idle": "home",
    "thinking": "think",
    "reflexion": "think",
    "parole": "speak",
    "speaking": "speak",
    "reponse": "speak",
    "outils": "tool",
    "outil": "tool",
}
OBJECT_NAMES = {
    "lys": "fleur",
    "flower": "fleur",
    "orbite": "atome",
    "ruban": "infini",
    "knot": "noeud",
    "planet": "saturne",
    "planete": "saturne",
    "wave": "onde",
    "butterfly": "papillon",
    "sphere": "saturne",
}


def phase_id(value):
    name = fold(value)
    name = PHASE_NAMES.get(name, name)
    if name not in PHASES:
        raise Problem("Phase inconnue. Choisis accueil, réflexion, réponse ou outils.")
    return name


def object_id(value):
    name = fold(value)
    name = OBJECT_NAMES.get(name, name)
    if name not in (*OBJECTS, "auto"):
        raise Problem("Objet inconnu. Choisis un objet avec /animations.")
    return name


def sequence(phase: str, elapsed: float, selected="auto", speed="normal", start_index=0):
    choices = SEQUENCES[phase]
    if selected in OBJECTS:
        choices = (selected,)
    if speed == "off":
        speed = "calme"
    period = 7.5 if phase == "think" else 9.0
    elapsed = max(0.0, elapsed) * ({"calme": 0.55, "rapide": 1.55}.get(speed, 1.0))
    idx = (start_index + int(elapsed / period)) % len(choices)
    fade = 1.0
    if len(choices) > 1:
        remainder = elapsed % period
        fade = 0.52 + 0.48 * min(
            1.0, (period - remainder) / 0.34, remainder / 0.34 if elapsed >= period else 1.0
        )
    return choices[idx], elapsed, fade


_DOTS = ((1, 8), (2, 16), (4, 32), (64, 128))
_LEVELS = " .:-=+*ox%#@"


class Field:
    """Deux points par quatre dans une cellule. Le plan de travail garde un rapport 1:1."""

    __slots__ = ("w", "h", "nx", "ny", "r", "tone", "bits", "peak", "total")

    def __init__(self, w, h):
        self.w, self.h = w, h
        self.nx, self.ny = w * 2, h * 4
        self.r = min(self.nx, self.ny) * 0.477
        self.tone = bytearray(self.nx * self.ny)
        self.bits = bytearray(w * h)
        self.peak = bytearray(w * h)
        self.total = [0] * (w * h)

    def xy(self, x, y, shade):
        i = int(self.w + x * self.r)
        j = int(self.h * 2 + y * self.r)
        self.put(i, j, shade)

    def put(self, x, y, shade):
        if not (0 <= x < self.nx and 0 <= y < self.ny) or shade <= 0:
            return
        pos = y * self.nx + x
        level = 30 if shade >= 30 else int(shade)
        prev = self.tone[pos]
        if level <= prev:
            return
        self.tone[pos] = level
        k = (y // 4) * self.w + x // 2
        self.bits[k] |= _DOTS[y & 3][x & 1]
        self.total[k] += level - prev
        if level > self.peak[k]:
            self.peak[k] = level

    def segment(self, x0, y0, x1, y1, v):
        n = int(max(abs(x1 - x0), abs(y1 - y0)) * self.r * 1.1) + 1
        for i in range(n + 1):
            t = i / n
            self.xy(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, v)

    def raster(self, ascii_only):
        out = []
        for j in range(self.h):
            line = []
            for k in range(j * self.w, (j + 1) * self.w):
                mask = self.bits[k]
                if not mask:
                    line.append((" ", 0))
                    continue
                count = mask.bit_count()
                v = round(self.peak[k] * 0.60 + 0.40 * self.total[k] / count)
                if ascii_only:
                    # Dans les anciennes consoles, jouer sur la densité de caractères.
                    ch = _LEVELS[min(len(_LEVELS) - 1, max(1, round(0.58 * count + 0.22 * v)))]
                else:
                    ch = chr(0x2800 + mask)
                line.append((ch, v))
            out.append(tuple(line))
        return tuple(out)


def _flower(f, t, level):
    # Axe, largeur de la corolle, torsion locale et point d'inflexion.
    # Les six pétales ont des silhouettes différentes, en perspective.
    # Un cycle fermé de dix secondes. Les oscillations sont des harmoniques
    # de la même phase, y compris les veines et le pollen.
    t = t * tau / 10
    x0 = -0.022 + 0.048 * sin(t) + 0.011 * sin(3 * t)
    y0 = -0.20 + 0.028 * cos(2 * t)
    sway = 0.052 * sin(t + 0.2) + 0.012 * sin(3 * t)
    pulse = 0.5 + 0.5 * cos(2 * t)
    r = f.r
    # Tige recourbée, plus claire sur la tranche.
    for i in range(int(r * 1.7) + 1):
        u = i / (int(r * 1.7) + 1)
        x = x0 * (1 - u) + 0.465 * sin(u * 2.20) ** 1.44 + 0.062 * u + 0.03 * sin(t - u * 2.9) * sin(pi * u)
        y = y0 + (1.015 - y0) * u
        f.xy(x, y, 13 + 7 * (1 - u))
        f.xy(x + 0.024, y, 7 + 5 * cos(2 * u))
        if i % 3 == 0:
            f.xy(x - 0.018, y, 19 - 10 * u)
    petals = [
        (-0.48, -0.64, 0.213, -0.013, 0.44),
        (0.285, -0.742, 0.208, -0.031, 0.54),
        (0.941, -0.15, 0.248, -0.153, 0.4),
        (-0.944, 0.131, 0.237, 0.081, 0.42),
        (0.669, 0.5, 0.233, 0.04, 0.57),
        (-0.341, 0.83, 0.253, 0.118, 0.63),
    ]
    for k, (vx, vy, width, bend, power) in enumerate(petals):
        angle = sway + 0.035 * sin(2 * t + k * 2.4)
        scale = 0.961 + 0.038 * pulse + 0.026 * cos(k + t)
        dx = (vx * cos(angle) - vy * sin(angle)) * scale
        dy = (vy * cos(angle) + vx * sin(angle)) * scale
        length = hypot(dx, dy)
        nx, ny = -dy / length, dx / length
        # Calcul inverse dans le plan du pétale. La surface est tramée en points.
        spread = (width + abs(bend) + 0.085) * r
        x1 = f.w + x0 * r
        y1 = 2 * f.h + y0 * r
        for iy in range(
            max(0, int(y1 + min(0, dy * r) - spread)), min(f.ny, int(y1 + max(0, dy * r) + spread + 1))
        ):
            y = (iy + 0.5 - y1) / r
            for ix in range(
                max(0, int(x1 + min(0, dx * r) - spread)), min(f.nx, int(x1 + max(0, dx * r) + spread + 1))
            ):
                x = (ix + 0.5 - x1) / r
                u = (x * dx + y * dy) / (length * length)
                if not 0.015 < u < 1.115:
                    continue
                a = x * nx + y * ny - bend * sin(pi * u)
                u -= 0.048 * (u**4) * sin(k * 3.14 + a * 23 + 0.23 * sin(t))
                if not 0 < u < 1:
                    continue
                w = (
                    width
                    * (sin(pi * (u**1.27)) ** power)
                    * (0.81 + 0.24 * u)
                    * (1 + 0.09 * sin(11 * u + 1.6 * k) + 0.055 * cos(25 * u + 2.2 * k))
                )
                v = a / max(0.001, w)
                if abs(v) > 1:
                    continue
                # Le bord ondulé et les nervures suivent la courbure.
                wave = sin(v * 10 + u * 2 + sin(k * 1.8)) * 0.5 + 0.5
                veins = (0.5 + 0.5 * cos(19 * v + 3 * u + 0.47 * k)) ** 4
                rim = max(0, (abs(v) - 0.80) / 0.20) ** 1.5
                tip = max(0, (u - 0.82) / 0.18)
                center = max(0, 1 - abs(v + 0.07 * sin(u * 6)) / 0.13)
                hash_value = ((ix * 37 + iy * 77 + ix * iy * 13 + ix * ix * 31) % 101) / 101
                fill = (
                    0.24 + 0.23 * wave + 0.13 * u + 0.66 * rim + 0.49 * tip + 0.45 * veins + 0.53 * center
                )
                if hash_value > fill:
                    continue
                glow = max(0, cos(5 * u - 2 * t + k * 0.65)) ** 7
                intensity = 3 + 6 * u + 6 * wave + 9 * veins + 11 * center + 17 * rim + 12 * tip + 7 * glow
                f.put(ix, iy, intensity * (0.86 + 0.14 * hash_value))
    # Étamines centrales recourbées, filet et grain de pollen.
    for k in range(8):
        offset = (k - 3.5) * 0.045
        height = 0.165 + 0.15 * (0.5 + 0.5 * sin(k * 2.82))
        for i in range(15):
            u = i / 14
            x = x0 + (offset + 0.059 * sin(k)) * (0.1 + 0.9 * u) + 0.027 * u * sin(2 * t + k)
            y = y0 - u * height + u * u * offset * 0.5
            f.xy(x, y, 19 + 7 * u)
        f.xy(x, y, 30)
        f.xy(x + 0.023, y, 29)
    for k in range(10):
        a = k * 2.4
        f.xy(x0 + 0.07 * cos(a), y0 + 0.059 * sin(a), 23 + 5 * cos(t * 3 + k))
    # Poussière peu dense, uniquement en dehors des pétales.
    for k in range(11):
        u = (k * 0.618 + t / tau) % 1
        x = (-1 if k % 2 else 1) * (0.78 + (k * 17 % 19) / 38) + 0.06 * sin(2 * t + k)
        f.xy(x, 0.90 - 1.71 * u, 18 * sin(pi * u) ** 2)


def _rotate(x, y, z, c, s, ct, st):
    a = x * c - z * s
    z = x * s + z * c
    return a, y * ct + z * st, z * ct - y * st


def _knot(f, t, level):
    # Trefoil tracé en 3D avec plusieurs brins de phase distincte.
    tilt = 0.52 * sin(t * 0.85)
    c, s = cos(tilt), sin(tilt)
    a = 0.28 + 0.38 * sin(t * 0.71)
    ca2, sa2 = cos(0.39 * t), sin(0.39 * t)
    ca, sa = cos(a), sin(a)
    for n in range(7):
        d = (n - 3) * 0.035
        for j in range(150):
            u = j * tau / 150
            x = (sin(u) + 2 * sin(2 * u)) / 3.35
            y = (cos(u) - 2 * cos(2 * u)) / 3.35
            z = -sin(3 * u) * 0.39
            x, y, z = _rotate(x * (1 + d), y * (1 + d), z + d * cos(3 * u), c, s, ca, sa)
            x, y = x * ca2 - y * sa2, x * sa2 + y * ca2
            u1 = u * 3 - 2.1 * t + n * 0.08
            f.xy(
                x * (1 + 0.10 * z),
                y * (1 + 0.10 * z),
                15 + 9 * z + 4 * cos(u1) + 5 * (n % 3 == 0) + 5 * max(0, cos(u1)) ** 8,
            )


def _planet(f, t, level):
    radius = 0.63
    orbit = 0.33 + 0.135 * cos(t * 0.94)
    for iy in range(f.ny):
        y = (iy + 0.5 - f.h * 2) / f.r
        if abs(y) > radius:
            continue
        for ix in range(f.nx):
            x = (ix + 0.5 - f.w) / f.r
            depth = radius**2 - y * y - x * x
            if depth < 0:
                continue
            z = sqrt(depth)
            tilt = y - 0.24 * x + 0.16 * z + 0.034 * sin(3 * x + t * 2)
            stripe = cos(tilt * 24 + 0.8 * sin(tilt * 11 + t) + 0.6 * cos(x * 5 - t))
            v = 11 + 11 * z + 5 * stripe + 6 * (y - x) + 10 * max(0, 1 - z * 6)
            if (ix * 7 + iy * 11) % 23 < 0.85 * v:
                f.put(ix, iy, v)
    for j in range(6):
        w = 0.85 + j * 0.047
        for i in range(165):
            a = i * tau / 165
            x = w * cos(a)
            y = sin(a) * 0.25 * w - x * orbit
            if sin(a) < 0 and x * x + y * y < radius**2:
                continue
            f.xy(x, y, 13 + 10 * (j in (1, 4)) + 5 * cos(a - t * 1.8))
    a = t * 1.3
    x = 1.24 * cos(a)
    y = 0.4 * sin(a) - orbit * x
    if y * y + x * x > radius**2 or sin(a) > 0:
        for i in range(17):
            f.xy(x + 0.05 * cos(i), y + 0.05 * sin(i), 30)
    for k in range(10):
        a = k * 2.39 + t * 0.11
        f.xy(1.28 * cos(a), 0.90 * sin(a), 12 + 8 * cos(t * 2.15 + k))


def _atom(f, t, level):
    for k in range(3):
        a = k * pi / 3 + t * 0.42
        c, s = cos(a), sin(a)
        for i in range(165):
            u = tau * i / 165
            x = 0.98 * cos(u)
            y = 0.34 * sin(u) * (0.89 + 0.25 * cos(t + k))
            f.xy(x * c - y * s, y * c + x * s, 17 + 7 * sin(u) + 4 * cos(2 * u + t))
        u = t * 2.6 + k * 2
        x = 0.98 * cos(u)
        y = 0.34 * sin(u) * (0.89 + 0.25 * cos(t + k))
        for i in range(22):
            f.xy(x * c - y * s + i * 0.003 * cos(i), y * c + x * s + i * 0.003 * sin(i), 30)
    for i in range(90):
        radius = 0.18 * sqrt(i / 90)
        f.xy(radius * cos(i * 2.4 + t), radius * sin(i * 2.4 + t), 30 - 10 * radius)


def _butterfly(f, t, level):
    # Deux paires d'ailes, articulées au thorax autour de leur propre axe.
    beat = cos(t * 3.4)
    for side in (-1, 1):
        for k in range(21):
            a = (k + 0.5) / 21
            for n in range(46):
                u = n / 45
                s = sin(pi * u)
                x = 0.055 + u * (0.7 + 0.23 * a + 0.21 * sin(pi * a)) - 0.065 * s
                y = -0.083 - 0.82 * u**0.94 * a + 0.07 * sin(u * 4) * (1 - a) + 0.024 * cos(15 * a) * u**6
                x *= 0.82 + 0.19 * beat
                y += 0.13 * beat * u + 0.07 * cos(t)
                value = 9 + 11 * (k % 5 == 0) + 7 * u + 9 * (n >= 43 or k in (0, 20)) + 3 * sin(u * 22)
                if n % 2 == 0 or k % 5 == 0:
                    f.xy(x * side, y, value)
                x2 = (0.022 + u * (0.23 + 0.6 * a + 0.13 * sin(pi * a))) * (0.83 + 0.14 * beat)
                y2 = u * (0.75 - 0.69 * a) + 0.13 * sin(5 * a + 0.25) * u + 0.08 * beat * u + 0.07 * cos(t)
                if n % 3 == 0 or k % 4 == 0:
                    f.xy(x2 * side, y2, value)
        f.segment(0, -0.16, 0.22 * side, -0.51, 21)
        f.xy(0.22 * side, -0.51, 29)
    f.segment(0, -0.27, 0, 0.32, 30)


def _sound(f, t, level):
    power = 0.45 + 0.45 * level + 0.08 * cos(t * 3.2)
    for n in range(11):
        strand = (n - 5) / 5
        for i in range(f.nx):
            x = (i + 0.5) / f.w - 1
            env = (1 - x * x) ** 2
            y = (
                0.51 * sin(8 * x - 2.9 * t + 2 * strand)
                + 0.27 * sin(12 * x + t * 2.3 + strand)
                + 0.20 * strand
            ) * env
            y += 0.1 * sin(19 * x - t * 4.1) * env
            y *= power * 1.1
            f.put(
                i,
                int((y + 1) * f.ny / 2),
                10 + 10 * env + 5 * cos(4 * x - 1.4 * t + strand) + 6 * (n in (0, 5, 10)),
            )
    for i in range(32):
        x = ((i * 0.618 + t * 0.085) % 1) * 2 - 1
        y = sin(12 * x + i * 2.32 + t) * (0.25 + 0.55 * level) * (1 - x * x)
        f.put(int((x + 1) * f.w), int((y + 1) * f.ny / 2), 16 + 10 * sin(t * 2 + i))


def _helix(f, t, level):
    phase = t * 2.55
    for i in range(f.nx):
        x = (i + 0.5) / f.w - 1
        z = x * 7.5 + phase
        a = 0.31 + 0.40 * (1 - 0.48 * abs(x)) * level
        for d in (-1, 1):
            v = 16 + d * 10 * cos(z)
            for k in range(4):
                f.put(i, round(f.h * 2 * (1 + d * (a + 0.028 * k) * sin(z))), v + 2 * k)
        if i % 4 == 1:
            for j in range(-10, 11, 2):
                f.put(i, round(f.h * 2 * (1 + 0.099 * j * a * sin(z))), 8 + 0.6 * abs(j))


def _infinity(f, t, level):
    for i in range(180):
        u = i * tau / 180
        for k in range(9):
            b = 0.16 * (k - 4)
            x = 0.85 * cos(u) * (0.99 + 0.15 * sin(t + b + u * 3))
            y = 0.63 * sin(2 * u + b * 0.7) * (0.60 + 0.43 * level) + 0.16 * sin(t * 2.7 + u * 4 + b)
            value = 12 + 8 * cos(u + t * 2.45 + b) + 7 * (k in (0, 4, 8)) + 4 * level
            f.put(int((x + 1) * f.w), int((y + 1) * f.ny / 2), value)


def _gem(f, t, level):
    points = []
    for i in range(6):
        a = i * pi / 3 + t * 1.2
        points.append((cos(a) * 0.77, sin(a) * 0.27, sin(a)))
    for i, (x, y, z) in enumerate(points):
        tx, ty, _ = points[(i + 1) % 6]
        f.segment(x, y, tx, ty, 21 + 6 * z)
        for h in (-0.87, 0.94):
            f.segment(x, y, 0.04 * sin(t), h, 18 + 9 * z)
    f.xy(0.04 * sin(t), -0.87, 30)


_DRAW = {
    "fleur": _flower,
    "noeud": _knot,
    "saturne": _planet,
    "papillon": _butterfly,
    "atome": _atom,
    "onde": _sound,
    "helice": _helix,
    "infini": _infinity,
    "cristal": _gem,
}


@lru_cache(maxsize=4)
def _cached_flower(height: int):
    # Le cache contient uniquement les masques de points et l'éclairement.
    # Les couleurs et les changements de thème restent calculés en direct.
    try:
        path = files("asclii").joinpath("lys.art")
        with ZipFile(BytesIO(path.read_bytes())) as z:
            filename = f"v1/{height}"
            stride = 2 * height * (height * 3 + 2)
            if z.getinfo(filename).file_size != 160 * stride:
                return None
            return z.read(filename)
    except (OSError, BadZipFile, KeyError):
        return None


def _bloom(width, height, tick, ascii_only):
    if width < height * 2 or height < 6 or height > 25:
        return None
    data = _cached_flower(height)
    if not data:
        return None
    internal = height * 3 + 2
    delta = (width - internal) // 2
    offset = (tick % 160) * height * internal * 2
    rows = []
    for y in range(height):
        row = []
        for x in range(width):
            col = x - delta
            if col < 0 or col >= internal:
                row.append((" ", 0))
                continue
            idx = offset + 2 * (y * internal + col)
            mask, v = data[idx], data[idx + 1]
            if not mask or not 1 <= v <= 30:
                row.append((" ", 0))
            elif ascii_only:
                row.append(
                    (_LEVELS[min(len(_LEVELS) - 1, max(1, round(0.58 * mask.bit_count() + 0.22 * v)))], v)
                )
            else:
                row.append((chr(0x2800 + mask), v))
        rows.append(tuple(row))
    return tuple(rows)


@lru_cache(maxsize=48)
def _raster(name, width, height, tick, energy, ascii_only):
    if name == "fleur":
        cached = _bloom(width, height, tick, ascii_only)
        if cached:
            return cached
    frame = Field(width, height)
    _DRAW[name](frame, tick / 16, energy / 8)
    return frame.raster(ascii_only)


def painting(
    name: str,
    width: int,
    height: int,
    elapsed: float,
    palette: Palette,
    *,
    energy=0.5,
    ascii_only=False,
    fade=1.0,
):
    """Lignes de fragments colorés communes à prompt_toolkit et Rich."""
    w, h = max(1, min(128, width)), max(1, min(42, height))
    tick = round(elapsed * 16)
    if name == "fleur":
        tick %= 160
    if name not in ("onde", "infini", "helice"):
        energy = 0.5
    cells = _raster(name, w, h, tick, max(0, min(8, round(energy * 8))), ascii_only)
    return colorize(cells, palette, fade)


def colorize(cells, palette, fade=1.0):
    result = []
    ramp = palette.ramp
    for row in cells:
        line = []
        last = None
        chars = []
        for ch, value in row:
            ink = ramp[round(value * fade)] if value else ""
            if ink != last and chars:
                line.append((last, "".join(chars)))
                chars = []
            chars.append(ch)
            last = ink
        line.append((last, "".join(chars)))
        result.append(line)
    return result
