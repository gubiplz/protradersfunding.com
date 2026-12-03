# How it works: step renders

Generated with Figma AI image generation (`generate_image`, model gpt-image-2.5-flare, 1536×1152 → 1280×960),
file "PTF — How it works illustrations" (https://www.figma.com/design/NCdUoGFVqb6TTfVzn65PSW).

Each step has two renders, one per theme, so nothing has to be keyed out:

| File | Background | Used when |
|---|---|---|
| `step-N-light.webp` / `@2x` | `#EEF3F6` (renders out at ≈ `#EAF0F5`) | light theme |
| `step-N-dark.webp` / `@2x` | `#0F182C` (renders out at ≈ `#091326`) | dark theme |

The background is then cut out with `scripts/render_alpha.py light|dark auto …@2x.webp` (alpha channel, see
`img/badges/README.md`), so the objects sit straight on the step card and `site.css` paints no tile behind them.
Sizes: 640×480 (`step-N-*.webp`) and 1280×960 (`@2x`), `cwebp -q 80`. `home.html` macro `step_pic` writes the srcset.

## Shared prompt

> Premium 3D product render, 3/4 view from slightly above, centered composition, the object fills about 65% of
> the frame with even margins. {OBJECT}. Soft studio lighting, gentle teal rim light, soft contact shadow.
> Clean seamless solid background color {#EEF3F6 (very light cool grey) | #0F182C (deep navy)}, no gradient
> vignette. No text, no numbers, no letters, no logos, no faces.

Palette: brushed gold `#C6A15B`, deep teal `#159E91`, satin navy metal.

## Objects

1. Three fanned premium metal payment-style cards slightly overlapping: one brushed silver, one brushed gold, one
   black obsidian with a thin gold edge; fine engraved guilloche pattern, subtle deep teal edge glow
   (mirrors the Starter / Pro / Elite challenge cards).
2. A sleek dark navy tablet lying at an angle, its screen showing an abstract glowing teal candlestick chart with
   no labels, and a polished gold key resting next to it.
3. A compact round bank vault door in satin dark navy metal with brushed gold bolts and handle wheel, swung half
   open, a soft teal glow inside and a neat small pile of gold coins at its base.
4. A modern smartphone standing at a slight angle, its screen showing an abstract glowing teal rising line chart
   with no labels, with four or five polished gold coins floating around it, fully inside the frame.
