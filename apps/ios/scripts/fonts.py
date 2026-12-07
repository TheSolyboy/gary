"""Make the TTF fonts the iPhone app bundles from the desktop app's @fontsource packages.

iOS cannot load WOFF, so the Latin subset of each weight is turned back into TrueType, with its
names set so every weight has its own PostScript name (the name SwiftUI's Font.custom uses).
All three fonts are under the SIL Open Font License 1.1; their LICENSE files are copied next to
them.

    cd apps/desktop && npm ci   # the @fontsource packages
    python3 apps/ios/scripts/fonts.py            # every font
    python3 apps/ios/scripts/fonts.py doto       # only the named packages

Needs fontTools (pip install fonttools). WOFF (zlib) needs nothing else.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "apps/desktop/node_modules/@fontsource"
OUT = ROOT / "apps/ios/Gary/Resources/Fonts"

STYLES = {400: "Regular", 500: "Medium", 600: "SemiBold", 700: "Bold", 900: "Black"}
FONTS = {
    "plus-jakarta-sans": ("Plus Jakarta Sans", "PlusJakartaSans", [400, 500, 600, 700]),
    "geist-mono": ("Geist Mono", "GeistMono", [400, 500]),
    # the dot-matrix face for counts and stats (the pixel layer, docs/design/STYLE.md)
    "doto": ("Doto", "Doto", [900]),
}


def build(only: list[str] | None = None) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for package, (family, ps_family, weights) in FONTS.items():
        if only and package not in only:
            continue
        for weight in weights:
            style = STYLES[weight]
            source = SOURCE / package / "files" / f"{package}-latin-{weight}-normal.woff"
            font = TTFont(source)
            font.flavor = None
            names = font["name"]
            full = f"{family} {style}"
            postscript = f"{ps_family}-{style}"
            for record in list(names.names):
                if record.nameID in (1, 2, 3, 4, 6, 16, 17):
                    names.removeNames(nameID=record.nameID)
            for name_id, value in (
                (1, family),
                (2, "Regular" if style == "Regular" else style),
                (3, f"{postscript};fontsource"),
                (4, full),
                (6, postscript),
                (16, family),
                (17, style),
            ):
                names.setName(value, name_id, 3, 1, 0x409)
                names.setName(value, name_id, 1, 0, 0)
            font["OS/2"].usWeightClass = weight
            target = OUT / f"{postscript}.ttf"
            font.save(target)
            print(target.relative_to(ROOT), target.stat().st_size)
        shutil.copy(SOURCE / package / "LICENSE", OUT / f"{ps_family}-OFL.txt")


if __name__ == "__main__":
    build(sys.argv[1:] or None)
