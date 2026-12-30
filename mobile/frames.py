"""Exporter les cellules braille du CLI, sans figer la palette dans l’APK."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from asclii.garden import PERIOD, frame  # noqa: E402
from asclii.motion import OBJECTS, _cached_flower, _raster  # noqa: E402
from asclii.palette import THEMES  # noqa: E402

dest = Path(sys.argv[1])
dest.mkdir(exist_ok=True, parents=True)
palette = THEMES["carmin"]
(dest / "ramp").write_text(" ".join(palette.ramp))
(dest / "fleur").write_bytes(_cached_flower(25))
for name in OBJECTS:
    if name == "fleur":
        continue
    with (dest / name).open("wb") as file:
        for tick in range(160):
            rows = _raster(name, 77, 25, tick, 4, False)
            file.write(bytes(n for row in rows for c, v in row for n in (ord(c) - 0x2800 if v else 0, v)))
with (dest / "veille").open("wb") as file:
    for tick in range(int(PERIOD * 16)):
        rows = frame(77, 27, tick / 16, palette)
        file.write(
            bytes(
                n
                for row in rows
                for style, s in row
                for c in s
                for n in (ord(c) - 0x2800 if c != " " else 0, palette.ramp.index(style) if style else 0)
            )
        )
