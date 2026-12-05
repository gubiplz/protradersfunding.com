# Checkout payment-method renders

Figma `generate_image` (gpt-image-2.5-flare, file NCdUoGFVqb6TTfVzn65PSW), one 3×1 sheet per theme (1536×864,
background #0F182C dark / #EEF3F6 light): gold coin stack = store credit, black obsidian card with a gold edge =
card, teal coin with a hexagon lattice and a gold rim = USDT. Cut with `scripts/cut_render_sheet.py` (card cropped by
hand, it is wider than its cell), background removed with `scripts/render_alpha.py`, then trimmed to the object and
saved as `{credit|card|crypto}-{light|dark}.webp` 64×64 and `@2x` 128×128. Shown via `uiPic('pay', name)` in
`portal-app.js` (checkout modal, `.pay-opt` in `portal-ui.css`).
