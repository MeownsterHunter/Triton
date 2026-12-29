# SPDX-License-Identifier: GPL-3.0-only
"""Regenerate small font subsets from the upstream TTFs listed in THIRD_PARTY.md."""
from pathlib import Path
import sys

from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from language_styles import SIGNS, WINGDINGS

scripts = {
    "NotoSansEgyptianHieroglyphs": "".join(SIGNS.values()),
    "NotoSansSymbols2": "".join(map(chr, WINGDINGS.values())),
    "NotoSansSymbols": "".join(map(chr, WINGDINGS.values())),
    "NotoEmoji": "💧",
    "NotoSansTamil": "".join(map(chr, range(0xB80, 0xC00))) + "\u200c\u200d",
}
if __name__ == "__main__":
    for name, text in scripts.items():
        font = TTFont(Path(sys.argv[1]) / f"{name}.ttf", recalcTimestamp=False)
        options = subset.Options()
        options.layout_features = ["*"]
        options.name_IDs = ["*"]
        sub = subset.Subsetter(options=options)
        sub.populate(text=text)
        sub.subset(font)
        family = "Triton " + name.removeprefix("Noto")
        for record in font["name"].names:
            if record.nameID in (1, 3, 4, 6, 16):
                title = family.replace(" ", "") if record.nameID == 6 else family
                record.string = title.encode(record.getEncoding())
        font.save(ROOT / "i18n" / (family.replace(" ", "") + ".ttf"))
