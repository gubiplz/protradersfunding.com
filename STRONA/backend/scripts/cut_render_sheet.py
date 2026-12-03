#!/usr/bin/env python3
"""Tnie arkusz renderow z Figmy (generate_image) na pojedyncze obrazki webp.

Arkusz to siatka COLS x ROWS rownych komorek, w kazdej jeden obiekt na jednolitym
tle. Dla kazdej komorki szukamy obiektu (piksele odbiegajace od koloru brzegu
komorki), ustawiamy kadr CROP_W x CROP_H na jego srodku (nie wychodzac poza
komorke w poziomie ani poza arkusz w pionie) i zapisujemy @2x oraz @1x.

Uzycie:
  cut_render_sheet.py SHEET.png OUT_DIR THEME COLS ROWS CROP_W CROP_H name1,name2,... [#KOLOR_TLA]

Opcjonalny #KOLOR_TLA wyrownuje tlo przy krawedziach kadru do koloru kafla
(potrzebne dla jasnych arkuszy, ktorych tlo bywa nierowne).

THEME to "light" albo "dark" (trafia do nazwy pliku: name-THEME.webp, name-THEME@2x.webp).
Nazwy ida wierszami, od lewej do prawej. Wymaga Pillow.
"""
import sys
from pathlib import Path

from PIL import Image, ImageChops


def object_center(cell: Image.Image) -> tuple[int, int]:
    """Srodek obiektu w komorce: bbox pikseli wyraznie innych niz tlo z brzegu."""
    w, h = cell.size
    edge = [cell.getpixel((x, y)) for x in range(0, w, 8) for y in (2, h - 3)]
    edge += [cell.getpixel((x, y)) for y in range(0, h, 8) for x in (2, w - 3)]
    bg = tuple(sorted(c[i] for c in edge)[len(edge) // 2] for i in range(3))
    diff = ImageChops.difference(cell, Image.new("RGB", cell.size, bg)).convert("L")
    box = diff.point(lambda v: 255 if v > 38 else 0).getbbox()
    if not box:
        return w // 2, h // 2
    return (box[0] + box[2]) // 2, (box[1] + box[3]) // 2


def flatten_edges(tile: Image.Image, hex_color: str) -> Image.Image:
    """Wyrownuje tlo przy krawedziach kadru do jednego koloru (kolor kafla w CSS).

    Arkusze z jasnym tlem maja szare plamy przy brzegach. Piksele jasne i malo
    nasycone (czyli tlo, nie obiekt) sa mieszane z `hex_color`, tym mocniej, im
    blizej krawedzi; srodek z obiektem i cieniem pod nim zostaje nietkniety.
    """
    r, g, b = tile.split()
    hi = ImageChops.lighter(ImageChops.lighter(r, g), b)
    lo = ImageChops.darker(ImageChops.darker(r, g), b)
    low_sat = ImageChops.subtract(hi, lo).point(lambda v: 255 if v < 20 else max(0, 255 - (v - 20) * 18))
    bright = hi.point(lambda v: 0 if v < 135 else min(255, (v - 135) * 6))
    ring = Image.radial_gradient("L").resize(tile.size).point(lambda v: 0 if v < 120 else min(255, (v - 120) * 4))
    mask = ImageChops.multiply(ImageChops.multiply(low_sat, bright), ring)
    rgb = tuple(int(hex_color.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    return Image.composite(Image.new("RGB", tile.size, rgb), tile, mask)


def main() -> None:
    sheet_path, out_dir, theme = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
    cols, rows, crop_w, crop_h = (int(v) for v in sys.argv[4:8])
    names = sys.argv[8].split(",")
    flat = sys.argv[9] if len(sys.argv) > 9 else None   # np. "#EAF0F5" dla jasnych arkuszy
    sheet = Image.open(sheet_path).convert("RGB")
    sw, sh = sheet.size
    cw, ch = sw // cols, sh // rows
    out_dir.mkdir(parents=True, exist_ok=True)
    for i, name in enumerate(names):
        cx0, cy0 = (i % cols) * cw, (i // cols) * ch
        ox, oy = object_center(sheet.crop((cx0, cy0, cx0 + cw, cy0 + ch)))
        # w poziomie trzymamy sie komorki, zeby nie zlapac sasiada
        left = min(max(cx0 + ox - crop_w // 2, cx0), cx0 + cw - crop_w) if crop_w <= cw else max(0, min(cx0 + ox - crop_w // 2, sw - crop_w))
        top = max(0, min(cy0 + oy - crop_h // 2, sh - crop_h))
        if crop_h <= ch:
            top = min(max(top, cy0), cy0 + ch - crop_h)
        tile = sheet.crop((left, top, left + crop_w, top + crop_h))
        if flat:
            tile = flatten_edges(tile, flat)
        tile.save(out_dir / f"{name}-{theme}@2x.webp", "WEBP", quality=82, method=6)
        tile.resize((crop_w // 2, crop_h // 2), Image.LANCZOS).save(
            out_dir / f"{name}-{theme}.webp", "WEBP", quality=82, method=6)
        print(f"{name}-{theme}: kadr {crop_w}x{crop_h} @ ({left},{top})")


if __name__ == "__main__":
    main()
