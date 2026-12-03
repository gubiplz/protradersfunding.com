# Panel renders: achievement badges, leaderboard trophies, empty states

Three folders share one pipeline: `img/badges/`, `img/podium/`, `img/empty/`.

Figma `generate_image` (gpt-image-2.5-flare, file `NCdUoGFVqb6TTfVzn65PSW`), one sprite sheet per theme
(1536×864), cut with `scripts/cut_render_sheet.py` into `<name>-{light|dark}.webp` and `@2x`, `webp -q 82`.
Then `scripts/render_alpha.py` cuts the background out (alpha channel), so the object sits straight on the glass
card in every theme: no tile behind it (a tile in the render colour always showed as a third tone between the card
and the image). Run it on the `@2x` files, it rewrites `@2x` and `1x` in place, in its own venv with
`pip install "rembg[cpu]"` (three segmentation models, ~550 MB, download to `~/.rembg` on the first run). Bump
`PIC_V` in `static/js/portal-app.js` and the `?v=` of the image URLs in `portal-ui.css` / `admin-ui.css`.

| Folder | Grid | Crop (@2x) | Names, row by row |
|---|---|---|---|
| `badges/` | 4×2 | 384×384 | `first_challenge, phase_passed, funded, first_payout, days_5, scaled, referrer, kyc` (the `key` of each achievement in `app/achievements.py`) |
| `podium/` | 3×1 | 480×600 | `silver, gold, bronze` |
| `empty/` | 2×2 | 576×432 | `journal, orders, certificates, payouts` |

```
python3 -I scripts/cut_render_sheet.py SHEET.png static/img/badges dark  4 2 384 384 first_challenge,...,kyc
python3 -I scripts/cut_render_sheet.py SHEET.png static/img/badges light 4 2 384 384 first_challenge,...,kyc "#EAF0F5"
VENV/bin/python scripts/render_alpha.py dark  "#091428" static/img/badges/*-dark@2x.webp
VENV/bin/python scripts/render_alpha.py light "#EAF0F5" static/img/badges/*-light@2x.webp
```

Background colours for `render_alpha.py`: badges, empty, rewards dark `#091428`, light `#EAF0F5`; podium dark
`#091729`, light `#EDF1F4`; steps `auto` (median of the crop edge).

The last argument on light sheets evens out the background near the crop edges: the model does not keep a light
backdrop perfectly flat. If a light sheet comes back with a dark vignette, regenerate it with the "high-key" opening
below instead of trying to rescue it.

## Prompts

Shared tail (dark): `3/4 view from slightly above, soft studio lighting, gentle teal rim light, soft contact shadow
under each object. Clean seamless solid background color #0F182C (deep navy), no gradient vignette. No text, no
numbers, no letters, no logos, no faces.` Light: same with `#EEF3F6 (very light cool grey)`.

Shared materials: `satin dark navy metal, brushed gold #C6A15B accents, glowing teal glass #159E91`.

**Badges** — "Sprite sheet of eight premium 3D product renders, two rows of four, invisible grid of 8 equal cells, no
dividers, each object centered in its cell and about 55% of the cell height, even margins, nothing touching cell
edges." Objects: (1) a brushed gold key lying on a small satin navy metal card with fine engraved guilloche; (2) an
archery target disc in navy metal with gold rings and a teal glass arrow in the bullseye; (3) a brushed gold crown on
a low round navy pedestal with a soft teal glow beneath; (4) a neat stack of gold coins with one coin standing on its
edge on a small navy tray; (5) a chunky desk calendar block in navy metal with two gold rings on top and five small
glowing teal square tiles on its face; (6) four ascending translucent teal glass steps with thin gold edges; (7) a
navy sphere on a gold ring base linked by thin glowing teal beams to two smaller navy spheres with gold rings; (8) a
navy metal shield with a thick brushed gold border and an embossed teal glass tick mark.

**Podium** — "Sprite sheet of three premium 3D product renders in one row, invisible grid of 3 equal cells, no
dividers, each object centered in its cell and about 62% of the cell height, even margins. Each object is an elegant
trophy cup with two slim handles on a short stepped satin dark navy metal base, fine engraved guilloche pattern on the
cup, the same shape and size in all three cells. Left: brushed silver. Middle: brushed gold. Right: brushed bronze
with a warm rose-copper tone."

**Empty states** — "Four premium 3D product renders, two rows of two, invisible grid of 4 equal cells…" Objects: a
closed navy leather notebook with gold corner caps and a gold fountain pen resting across it; a small neat stack of
blank cream paper sheets held by a brushed gold binder clip, on a thin navy tray; a rolled cream certificate scroll
tied with a navy ribbon and a round gold wax seal; an open shallow navy metal coin tray, empty except for one gold
coin, with a soft teal glow inside. The light sheet needed this opening to stay light: "High-key bright product photo
sprite sheet on a perfectly flat, evenly lit, very light cool grey background #EEF3F6 that is the same uniform colour
edge to edge and in every corner: no vignette, no dark corners, no gradient, no spotlight, no grey clouds."
