# Loyalty reward renders

Figma `generate_image` (gpt-image-2.5-flare, file NCdUoGFVqb6TTfVzn65PSW), one 1×3 sprite sheet per theme
(1536×864), each cell cut around the object onto a 2:1 canvas: `reward-{15|25|35}-{light|dark}.webp` 240×120 and
`@2x` 480×240, `cwebp -q 82`. Silver = 15%, gold = 25%, obsidian with a gold edge = 35% (the challenge card metals).
`portal-app.js` `rwPic()` writes both and shows the one for the current theme. The files have an alpha channel
(`scripts/render_alpha.py`, see `img/badges/README.md`), so `portal-ui.css` clears the tile `portal.css` paints
under `.rw-pic`.

Sheet prompt: "Sprite sheet of three premium 3D product renders in one row, invisible grid of 3 equal cells, no
dividers, each object centered in its cell and about 45% of the cell height, even margins. Each object is a premium
metal discount voucher ticket with notched semicircle cut-outs on both short edges and a small round punched hole,
lying at a slight angle, 3/4 view from slightly above, fine engraved guilloche pattern on its face, rounded corners.
Left: brushed silver. Middle: brushed gold. Right: black obsidian with a thin polished gold edge. Soft studio
lighting, gentle deep teal rim light, soft contact shadow under each. Clean seamless solid background color
{#0F182C (deep navy) | #EEF3F6 (very light cool grey)}, no gradient vignette. No text, no numbers, no letters, no
percent signs, no logos, no faces."
