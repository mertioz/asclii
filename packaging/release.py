"""Préparer les avis de licence et le ZIP portable depuis la sortie de PyInstaller."""

from __future__ import annotations

import shutil
import sys
import tomllib
from importlib.metadata import distribution
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]


def notices(target: Path):
    target.mkdir(exist_ok=True)
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", target / "Python.txt")
    lines = ["Python " + sys.version.split()[0]]
    packages = [
        s.split("==")[0] for s in (ROOT / "requirements.lock").read_text("utf-8").splitlines() if "==" in s
    ]
    if (target.parent / "_internal/charset_normalizer").is_dir():
        packages.append("charset-normalizer")
    for package in [*packages, "pyinstaller"]:
        meta = distribution(package)
        lines.append(f"{meta.name} {meta.version}")
        for item in meta.files or ():
            if ".dist-info/" not in str(item) or not item.name.upper().startswith(
                ("LICENSE", "LICENCE", "NOTICE", "COPYING", "AUTHORS")
            ):
                continue
            path = target / package / item.name
            path.parent.mkdir(exist_ok=True)
            shutil.copyfile(meta.locate_file(item), path)
    (target / "INDEX.txt").write_text("\n".join(lines) + "\n", "utf-8")


def main():
    destination = Path(sys.argv[1]).resolve()
    app = destination / "asclii"
    if not (app / "asclii.exe").is_file() or not (app / "_internal/asclii/lys.art").is_file():
        raise SystemExit("Compile la version en dossier avec build.ps1 avant de créer la distribution.")
    version = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    (destination / "current.txt").write_text(version, "ascii")
    shutil.copyfile(ROOT / "LICENSE", app / "LICENSE")
    shutil.copyfile(ROOT / "docs/guide.html", app / "Guide.html")
    notices(app / "licenses")
    with ZipFile(
        destination / "asclii-windows-x64.zip", "w", compression=ZIP_DEFLATED, compresslevel=7
    ) as bundle:
        for path in sorted(app.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(app)
            if (
                path.suffix in (".dpapi", ".sqlite3", ".env")
                or path.name == "config.json"
                or (len(rel.parts) > 1 and rel.parts[0] not in ("_internal", "licenses"))
            ):
                raise ValueError(f"Fichier inattendu dans le paquet · {rel}")
            bundle.write(path, "asclii/" + rel.as_posix())


if __name__ == "__main__":
    main()
