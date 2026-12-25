---
name: pixel-theme-studio
description: >-
  Create animated 2026 high-bit pixel-art Antigravity UI themes (palette, syntax,
  animated WebP Home art, subtle SVG Chat art) and optional simulated Antigravity Home
  showcase GIFs. Use when the user asks for an illustrated or animated pixel-art
  Antigravity theme, or a framed showcase GIF of one.
---

# Pixel Theme Studio

Build animated 2026 high-bit pixel-art themes for Antigravity, using the built-in `theme` skill's
plugin schema (`~/.gemini/config/plugins/<dir>/`) and reserved-label rules.

Let `$SKILL_DIR` be the directory containing this `SKILL.md` file, and `$PLUGIN_DIR` be
`~/.gemini/config/plugins/<dir>`. Always invoke bundled scripts through `"$SKILL_DIR/scripts/..."`
so commands work from any working directory.

## Workflow

Follow these steps in order. Each step has a checkable completion criterion.

### 1. Lock the brief

Confirm only what is unspecified: scene subject, dark vs. light mode, whether to include a subtle
Chat wallpaper (default: yes), and whether to also export a simulated Antigravity Home showcase
GIF.

Done when: scene, mode, surfaces, and output targets are settled.

### 2. Generate the 2026 high-bit pixel-art base

Dispatch `image-generator` (or use a user-supplied `16:9` pixel-art image) for a `16:9` widescreen
32-bit pixel-art illustration (style anchors: *Eastward*, *Hyper Light Drifter*, *Blasphemous*,
*Backbone*). Require:

- Heroic `3/4` perspective rather than a flat side-scroller.
- Critical focal details in the upper half (ideally upper third) of the frame, because
  Antigravity's Home vertical fade mask drops from `100%` at `12%` height to `60%` at `35%`,
  `25%` at `55%`, and `0%` at `85%`.
- Lower third tapering naturally into the theme's `background` hex (dark for dark mode, light for
  light mode) so the fade and composer blend cleanly.
- Zero text, zero UI chrome, zero watermarks, zero borders.

Inspect the base image with `read_file` before animating. Regenerate if composition, framing, or
art quality misses the brief.

Done when: one verified `16:9` base image passes visual inspection.

### 3. Generate animated frames and encode Home WebP

Read [`ANIMATION-RECIPES.md`](ANIMATION-RECIPES.md) and write a deterministic Python frame
generator that animates only elements physically producing motion or particles in the scene (fire,
sparks, plasma blades, cloth in wind, rain, occasional lightning, beacons).

- **Frame contract:** Run a `2x` nearest-neighbor pixel-cluster pass (`480x270 -> 960x540`) before
  drawing pixel particles, and render frames `0` through `N - 1` into a dedicated scratch directory
  as `frame_0000.png .. frame_0095.png` (`N = 96` @ `12 fps` = `8.0s`).
- **Seamless loop:** Frame-based particle periods must divide `N` (`{12, 16, 24, 48}` for `96`);
  normalized sine waves `sin(2 * pi * t * k)` close for any integer `k`.
- **Encode:** Run:
  ```bash
  python3 "$SKILL_DIR/scripts/encode_webp.py" \
    --frames-dir "$SCRATCH/home_frames" \
    --out "$PLUGIN_DIR/assets/<id>-home.webp" \
    --fps 12
  ```
  (Uses Pillow's native animated WebP encoder, `<= 4 MiB`, avoiding macOS `ffmpeg` builds without
  `libwebp`.)

Done when: `$PLUGIN_DIR/assets/<id>-home.webp` exists, loops seamlessly, and is `<= 4 MiB`.

### 4. Author palette, syntax, and quiet Chat SVG

Write `$PLUGIN_DIR/plugin.json` and `$PLUGIN_DIR/themes/<id>.json` matching the scene's atmosphere:

- Ground `background` in the base image's lower-edge hex so Antigravity's Home fade blends cleanly.
- Keep `wallpapers.home` at `rendering: "pixelated"`, `opacity: 1`.
- If Chat wallpaper is included, write a lightweight low-contrast `assets/<id>-chat.svg`
  (`viewBox="0 0 320 180"`, `shape-rendering="crispEdges"`, `opacity: ~0.44`, valid UTF-8 XML with
  no `DOCTYPE`) with sparse edge motion, `@media (prefers-reduced-motion: reduce)`, and a quiet
  center reading column.

Done when: manifest, theme JSON, and wallpaper assets are in place.

### 5. Optional: export a simulated Antigravity showcase GIF

If the user asked for a shareable GIF, read [`SHOWCASE-GIF.md`](SHOWCASE-GIF.md). Regenerate a
fresh frame sequence matched to the GIF loop length (`144` frames @ `16 fps` = `9.0s` at `1184x648`
cover-cropped, or `96` frames @ `12 fps` = `8.0s` for smaller mobile-friendly GIFs; never truncate
a longer loop) using frame-based particle periods that divide `N` (`{12, 16, 24, 48}` work for both
`96` and `144`), then run:

```bash
python3 "$SKILL_DIR/scripts/frame_showcase_gif.py" \
  --frames-dir "$SCRATCH/gif_frames" \
  --theme "$PLUGIN_DIR/themes/<id>.json" \
  --out "/path/to/showcase.gif" \
  --fps 16
```

(Pass `--fps 12` when rendering a `96`-frame sequence.)

Done when: showcase GIF exists and passes the `--max-mb` ceiling (`<= 15 MiB`; prefer `<= 5 MiB`
for X mobile).

### 6. Validate and visually inspect

1. Run:
   ```bash
   python3 "$SKILL_DIR/scripts/validate_theme.py" --require-animated-home "$PLUGIN_DIR"
   ```
   - **Failures (exit `1`, must fix):** missing or invalid `plugin.json`, JSONC syntax errors in
     theme files (reported with line/column caret snippets), theme files `> 64 KiB` or `> 32` per
     plugin, invalid `mode` (`dark` or `light`), duplicate theme `id`, reserved built-in preset
     `label`, missing core seeds or invalid seed/`syntax.*` hex colors, contrast failures
     (`>= 4.5:1` for `foreground` and `primaryForeground`/`primary`; `>= 3.0:1` for
     `codeForeground`, `link`, `success`, `warning`, `error`, and `syntax.comment` over both
     `background` and `card`, printed with lighten/darken fix hints), invalid wallpaper `opacity`
     (must be in `(0, 1]`) or `rendering` (`auto` or `pixelated`), missing/escaping/oversized
     assets (`<= 512 KiB` SVG, `<= 4 MiB` raster/WebP), invalid/non-UTF-8/`DOCTYPE` SVG XML, or
     missing `wallpapers.home` / a `wallpapers.home` that is not an animated `.webp` with
     `rendering: "pixelated"`.
   - **Warnings (exit `0`, review before handoff):** duplicate `(mode, label)` registrations across
     files, unknown wallpaper surfaces outside `home`, `chat`, and `chatColumn`, `wallpapers.home`
     with `opacity != 1` under `--require-animated-home`, and animated SVGs missing
     `prefers-reduced-motion`.
2. Inspect at least two contrasting rendered frames (for example, peak action vs. calm, or
   alternating light/flame phases) with `read_file` to verify crisp pixels, clean particle
   origins, and unobstructed framing.
3. Hand off with a clickable `[<Display Name>](customization://<dir>)` link and apply
   instructions (**Apply** under **Themes**, then open **New chat**; switch anytime under
   **Settings > Appearance > Preset**).

Done when: validator exits `0`, contrasting frames pass visual inspection, and the apply link is
returned.
