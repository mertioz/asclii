"""Régénère les 160 trames indépendantes de la couleur du lys de l'accueil."""

import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "src"))
from asclii.motion import Field, _flower  # noqa: E402


def generate(path):
    tmp = path.with_suffix(".building")
    with ZipFile(tmp, "w") as archive:
        for h in range(6, 26):
            data = bytearray()
            for tick in range(160):
                field = Field(h * 3 + 2, h)
                _flower(field, tick / 16, 0.5)
                for row in field.raster(False):
                    for ch, shade in row:
                        data.extend((0 if ch == " " else ord(ch) - 0x2800, shade))
            item = ZipInfo(f"v1/{h}")
            archive.writestr(item, data, compress_type=ZIP_DEFLATED, compresslevel=7)
            print(f"Lys · hauteur {h} · 160 images", flush=True)
    tmp.replace(path)


if __name__ == "__main__":
    generate(root / "src" / "asclii" / "lys.art")
