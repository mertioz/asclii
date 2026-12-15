"""Veille du terminal. Géométrie du lys et métamorphoses en points, sans image ni réseau."""

from __future__ import annotations

from functools import lru_cache
from math import atan2, cos, hypot, pi, sin, tau

from .motion import Field, _butterfly, _knot, _planet, colorize

PERIOD = 42
# Début de la scène, fin du mouvement propre, fin de la métamorphose.
SCENES = ((0, 9, 13), (13, 19, 23), (23, 29, 33), (33, 38, PERIOD))


def smooth(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


@lru_cache(maxsize=12)
def _petal_rows(n):
    rows = []
    for i in range(1, n + 1):
        u = i / n
        wave = sin(pi * u)
        broad = sin(pi * u**1.38) ** 0.73
        # Cantonner les reflets les plus clairs au bord et à la nervure médiane.
        cross = []
        steps = max(1, round(0.226 * n * broad))
        for j in range(-steps, steps + 1):
            v = j / steps
            noise = ((i * 43 + j * 73 + i * j * 13 + j * j * 37) % 103) / 103
            veins = max(0, cos(v * 17 + 1.8 * u)) ** 6
            rim = abs(v) ** 9
            if noise > 0.22 + 0.36 * veins + 0.78 * rim + 0.9 * (j == 0):
                continue
            shade = 4 + 5 * u + 15 * rim + 10 * veins + 15 * (j == 0) + 4 * noise + 3 * (v < 0)
            cross.append((v, v * v, shade))
        rows.append((u, wave, broad, cross))
    return rows


def _lily(f, t, _):
    opening = smooth((t - 0.3) / 6.4)
    sway = sin(t * 0.84)
    ox = -0.02 + 0.053 * sway
    oy = 0.14 - 0.27 * opening + 0.019 * cos(t * 1.7)
    # La tige se redresse à mesure que le bouton prend du volume.
    n = max(15, round(f.r * 1.22))
    for i in range(n + 1):
        u = i / n
        x = ox * (1 - u) + 0.43 * sin(2.5 * u) ** 1.7 + 0.08 * u
        y = oy + u * (1.01 - oy)
        for k in (-1, 0, 1):
            f.xy(x + k * 0.017, y, 14 - 5 * k + 5 * sin(u * pi - t))
        if i in (n * 2 // 3, n * 7 // 8):
            side = 1 if i == n * 2 // 3 else -1
            for j in range(n):
                v = j / n
                arch = sin(pi * v)
                for rib in (-1, -0.45, 0, 0.45, 1):
                    f.xy(
                        x + side * v * (0.46 + 0.039 * opening),
                        y - v * (0.22 + 0.07 * side + 0.03 * sway) + (0.058 * rib - 0.064) * arch,
                        (10 + 10 * (rib == 0) + 4 * sin(8 * v - t)) * (1 - 0.25 * v),
                    )

    # Six surfaces en cornet. Chaque verticille se déploie à son rythme.
    rows = _petal_rows(n)
    tilt = 0.35 + opening * 0.98 + 0.04 * sway
    ct, st = cos(tilt), sin(tilt)
    for k in (4, 5, 3, 0, 2, 1):
        spread = smooth((t - 0.4 - (k % 2) * 0.78 - 0.10 * k) / 5.3)
        angle = k * pi / 3 + 0.23 + 0.068 * sway + 0.15 * spread
        ca, sa = cos(angle), sin(angle)
        length = 0.89 + 0.052 * cos(k * pi + t * 0.46)
        for u, wave, broad, cross in rows:
            radius = (1 - spread) * (0.145 * wave + 0.029 * u) + spread * u * length
            rise = u * (0.86 - 0.92 * spread) + wave * (0.05 + 0.20 * spread)
            rise += spread * u**3 * (0.12 * sin(k * 4 + t * 1.2) + 0.14 * cos(u * 7 + k))
            radius += 0.019 * sin(u * 12 + k) * wave * spread
            breadth = (0.091 + 0.128 * spread) * broad * (1 + 0.087 * sin(16 * u + 1.4 * k))
            glint = 8 * max(0, cos(5 * u - 1.9 * t + k)) ** 6
            for v, cup, shade in cross:
                side = v * breadth + 0.035 * wave * sin(4 * u + 1.2 * k)
                z = rise + cup * broad * 0.084 * spread
                x = radius * ca - side * sa
                depth = radius * sa + side * ca
                y = depth * st - z * ct
                light = shade + glint + 3.2 * depth + spread * 4 * u**3
                f.xy(ox + x, oy + y, light)
    for k in range(9):
        angle = k * 2.4 + t * 0.2
        size = 0.23 + 0.12 * cos(2 * k)
        for j in range(12):
            u = opening * j / 11
            x = ox + u * u * 0.199 * sin(angle)
            y = oy + u * (0.161 * cos(angle) - size * 0.49)
            f.xy(x, y, 23 + u * 5)
        for i in range(8):
            f.xy(x + 0.027 * cos(i), y + 0.019 * sin(i), 30)


_DRAW = (_lily, _butterfly, _planet, _knot)


def _shape(which, t, w, h):
    field = Field(w, h)
    _DRAW[which](field, t, 0.5)
    return field


def _particles(field):
    # Associer les points par secteur angulaire puis par rayon pour que les
    # contours restent identifiables pendant la rotation.
    points = []
    for pos, light in enumerate(field.tone):
        if light:
            y, x = divmod(pos, field.nx)
            x, y = x + 0.5 - field.w, y + 0.5 - field.h * 2
            points.append((int(atan2(y, x) * 15), hypot(x, y), x, y, light))
    points.sort()
    return points


@lru_cache(maxsize=8)
def _paths(which, w, h):
    start, stop, _ = SCENES[which]
    left = _particles(_shape(which, stop - start, w, h))
    right = _particles(_shape((which + 1) % len(SCENES), 0, w, h))
    count = max(len(left), len(right))
    paths = []
    if not left or not right:
        return paths
    for i in range(count):
        _, _, x, y, v = left[i * len(left) // count]
        _, _, tx, ty, tv = right[i * len(right) // count]
        phase = i * 2.399963
        paths.append((x, y, tx - x, ty - y, v, tv - v, sin(phase), cos(phase)))
    return paths


def _transform(which, u, w, h):
    field = Field(w, h)
    v = smooth(u)
    envelope = sin(pi * v)
    angle = 0.98 * envelope * (1 if which % 2 else -1)
    ca, sa = cos(angle), sin(angle)
    radius = field.r * envelope * 0.16
    for x, y, dx, dy, shade, dl, a, b in _paths(which, w, h):
        # Une impulsion radiale détache la poussière de la première surface.
        # Chaque grain revient exactement sur son point cible aux deux extrémités.
        q = v + 0.09 * envelope * a
        px = x + q * dx + radius * (b + 0.35 * a)
        py = y + q * dy + radius * (a - 0.22 * b)
        light = (shade + q * dl) * (1 + envelope * (0.38 * b - 0.1))
        field.put(int(w + px * ca - py * sa), int(2 * h + px * sa + py * ca), light)
    return field


def frame(width, height, elapsed, palette, *, ascii_only=False, speed="normal"):
    """Une boucle entière. Taille plafonnée même dans un terminal en 4K."""
    h = max(1, min(38, height - 2, width // 2))
    w = max(1, min(width, round(h * 3.1)))
    t = elapsed * {"calme": 0.65, "rapide": 1.35}.get(speed, 1.0) % PERIOD
    for which, (start, stop, end) in enumerate(SCENES):
        if t < end:
            if t < stop:
                field = _shape(which, t - start, w, h)
            else:
                field = _transform(which, (t - stop) / (end - stop), w, h)
            break
    # Des grains de pollen restent en mouvement continu, y compris à la jonction.
    for i in range(42):
        u = (i * 0.618034 + t * (2 + i % 4) / PERIOD) % 1
        a = i * 2.4 + tau * t * (1 + i % 3) / PERIOD
        x = (1 if i % 2 else -1) * (0.62 + (i * 37 % 31) / 40) + 0.14 * sin(a)
        y = 1.025 - 2.05 * u
        light = (13 + 9 * cos(a * 3)) * sin(pi * u) ** 2
        field.xy(x, y, light)
        if light > 20:
            field.xy(x + 0.019, y, light * 0.62)
            field.xy(x, y + 0.025, light * 0.62)
    return colorize(field.raster(ascii_only), palette)
