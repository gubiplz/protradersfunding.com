#!/usr/bin/env python3
"""Wycina tlo z renderow z Figmy, zeby obiekt lezal wprost na karcie.

Rendery (badges, empty, podium, rewards) maja wypalone tlo w kolorze kafla
(dark ~#091428, light ~#EAF0F5) z winieta i plamami. Karty w panelu sa
polprzezroczystym szklem, wiec kafel w kolorze renderu zawsze odcinal sie od
karty (trzy tony: karta, kafel, obrazek). Po tym skrypcie render ma kanal alfa:

* obiekt jest nieprzezroczysty: suma masek trzech modeli segmentacji (rembg:
  ISNet, U2Net, BiRefNet-lite; kazdy z osobna gubi czesc granatowych obiektow
  na granatowym tle: notes, plytke pod kluczem, podstawe korony), z wypelnionym
  wnetrzem (szklane srodki tarcz model widzi jako polprzezroczyste),
* poswiata (dark) albo cien (light) zostaje polprzezroczysta, ale tylko w waskim
  pasie wokol obiektu (color-to-alpha wzgledem koloru tla, w jedna strone:
  w ciemnym motywie to, co jasniejsze od tla, w jasnym to, co ciemniejsze),
  wiec winieta i plamy tla dalej od obiektu znikaja,
* krawedzie kadru sa wygaszone, wiec nigdzie nie ma prostokata.

Uzycie (na plikach @2x; zapisuje @2x i 1x w miejscu):
  render_alpha.py THEME #KOLOR_TLA plik1@2x.webp [plik2@2x.webp ...]

THEME: "dark" albo "light". Kolory tla: badges/empty/rewards dark #091428,
light #EAF0F5; podium dark #091729, light #EDF1F4; "auto" = mediana brzegu kadru
(steps/, gdzie kazdy render ma troche inny odcien tla).
Wymaga Pillow, numpy i rembg (`pip install "rembg[cpu]"`; modele, razem ok. 550 MB,
pobieraja sie do ~/.rembg przy pierwszym uruchomieniu). Uruchamiac w osobnym venv,
nie w venv aplikacji.
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

FEATHER = 0.07     # czesc boku kadru wygaszana przy krawedzi
NOISE = 0.03       # alfa ponizej tego = czyste tlo
# pas poswiaty (dark) / cienia (light) wokol obiektu: szerokosc (czesc krotszego boku) i sila.
# Jasne arkusze maja szare plamy tla przy obiekcie, wiec cien w light jest wezszy i slabszy.
BAND = {"dark": (0.07, 1.0), "light": (0.035, 0.5)}


def _l(a: np.ndarray) -> Image.Image:
    return Image.fromarray(np.round(np.clip(a, 0, 1) * 255).astype(np.uint8))


def _f(im: Image.Image) -> np.ndarray:
    return np.asarray(im, dtype=np.float64) / 255.0


def fill_holes(mask: Image.Image) -> Image.Image:
    """Binarna maska z wypelnionymi dziurami: tlo = to, co da sie zalac od krawedzi."""
    m = mask.copy()
    w, h = m.size
    for p in [(x, y) for x in range(w) for y in (0, h - 1)] + [(x, y) for y in range(h) for x in (0, w - 1)]:
        if m.getpixel(p) == 0:
            ImageDraw.floodfill(m, p, 128)
    return Image.fromarray(np.where(np.array(m) == 128, 0, 255).astype(np.uint8))


def object_alpha(model_mask: np.ndarray) -> tuple[np.ndarray, Image.Image]:
    """Alfa obiektu: maska modelu + pelne wnetrze sylwetki (z miekka krawedzia modelu)."""
    solid = fill_holes(_l(model_mask > 0.25))
    core = solid.filter(ImageFilter.MinFilter(5)).filter(ImageFilter.GaussianBlur(1.5))
    return np.maximum(model_mask, _f(core)), solid


def glow_alpha(rgb: np.ndarray, bg: np.ndarray, theme: str, solid: Image.Image) -> np.ndarray:
    """Poswiata/cien: color-to-alpha w jedna strone, tylko w pasie wokol obiektu."""
    if theme == "dark":
        a = np.clip((rgb - bg) / np.maximum(1.0 - bg, 1e-6), 0, 1)
    else:
        a = np.clip((bg - rgb) / np.maximum(bg, 1e-6), 0, 1)
    a = _f(_l(a.max(axis=2)).filter(ImageFilter.GaussianBlur(1.2)))   # bez szumu renderu
    width, strength = BAND[theme]
    r = max(3, int(min(solid.size) * width))
    band = solid.filter(ImageFilter.MaxFilter(2 * (r // 2) + 1)).filter(ImageFilter.GaussianBlur(r / 2))
    return a * _f(band) * strength


def edge_ramp(w: int, h: int) -> np.ndarray:
    def ramp(n: int) -> np.ndarray:
        t = np.clip(np.minimum(np.arange(n) + 0.5, n - np.arange(n) - 0.5) / (n * FEATHER), 0, 1)
        return t * t * (3 - 2 * t)
    return np.outer(ramp(h), ramp(w))


MODELS = ("isnet-general-use", "u2net", "birefnet-general-lite")


def process(path: Path, theme: str, bg_hex: str, sessions) -> None:
    from rembg import remove

    im = Image.open(path).convert("RGB")
    rgb = _f(im)
    if bg_hex == "auto":   # mediana pikseli z brzegu kadru (rendery o roznym odcieniu tla)
        edge = np.concatenate([rgb[:4].reshape(-1, 3), rgb[-4:].reshape(-1, 3),
                               rgb[:, :4].reshape(-1, 3), rgb[:, -4:].reshape(-1, 3)])
        bg = np.median(edge, axis=0)
        bg_hex = "#%02x%02x%02x" % tuple(int(round(v * 255)) for v in bg)
    else:
        bg = np.array([int(bg_hex.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float64) / 255.0

    masks = [_f(remove(im, session=s, only_mask=True).convert("L")) for s in sessions]
    a_obj, solid = object_alpha(np.maximum.reduce(masks))
    alpha = np.maximum(a_obj, glow_alpha(rgb, bg, theme, solid))
    # kolor tak, zeby zlozenie na kolorze tla dalo oryginal
    color = np.clip(bg + (rgb - bg) / np.maximum(alpha, 1e-6)[..., None], 0, 1)
    alpha = alpha * edge_ramp(im.width, im.height)
    alpha = np.where(alpha < NOISE, 0, (alpha - NOISE) / (1 - NOISE))
    color = np.where(alpha[..., None] > 0, color, bg)   # gladkie RGB pod pelna przezroczystoscia = mniejszy plik

    rgba = Image.fromarray(np.round(np.dstack([color, alpha]) * 255).astype(np.uint8), "RGBA")
    rgba.save(path, "WEBP", quality=82, alpha_quality=80, method=6)
    small = rgba.convert("RGBa").resize((im.width // 2, im.height // 2), Image.LANCZOS).convert("RGBA")
    small.save(path.with_name(path.name.replace("@2x", "")), "WEBP", quality=82, alpha_quality=80, method=6)
    print(f"{path.name}: alfa, tlo {bg_hex}")


def main() -> None:
    if len(sys.argv) < 4 or sys.argv[1] not in ("dark", "light"):
        sys.exit(__doc__)
    theme, bg_hex, files = sys.argv[1], sys.argv[2], [Path(f) for f in sys.argv[3:]]
    bad = [f for f in files if "@2x" not in f.name]
    if bad:
        sys.exit(f"podaj pliki @2x: {bad}")
    from rembg import new_session
    sessions = [new_session(m) for m in MODELS]
    for f in files:
        process(f, theme, bg_hex, sessions)


if __name__ == "__main__":
    main()
