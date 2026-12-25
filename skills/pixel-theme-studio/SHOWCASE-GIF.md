# Simulated Antigravity Home Showcase GIF

Use `"$SKILL_DIR/scripts/frame_showcase_gif.py"` to wrap rendered `frame_<digits>.png` files inside
a simulated `1280x720` (`16:9`) Antigravity Home window (`1184x648` frame) for sharing on X,
LinkedIn, or a README.

## UI fidelity and defaults

- **Faithful Home mask:** Applies Antigravity's Home vertical fade (`100%` at `0-12%`, `60%` at
  `35%`, `25%` at `55%`, `7%` at `72%`, `0%` at `85-100%`) and centered `object-cover`
  nearest-neighbor scaling (compositing transparent frames over `background`).
- **Frosted greeting pill and soft elevation shadows:** Blurs the actual composited artwork behind
  the greeting pill with a translucent `card` tint, subtle top specular sheen, and two-layer
  ambient/contact shadows under the window, greeting pill, and composer card.
- **Dark and light mode parity with theme tokens:** Honors `mode` (falling back to `background`
  luminance), `homeGlow` (falling back to `primary`), `border`, `cardBorder` (falling back to
  `border`), `card`, `background`, `foreground`, and `primary`. Tunes stage backdrop, glow,
  shadows, recessed input contrast (distinct even on `#000000` or `#ffffff` cards), and hue-tinted
  muted/placeholder text per mode.
- **Adaptive sidebar icon contrast:** Samples the local luminance behind the top-left sidebar toggle
  on each frame so the icon switches cleanly between light and dark over changing artwork.
- **Dynamic font-metric layout and overflow handling:** Renders `2x` supersampled system sans-serif
  text (auto-detected on macOS, Linux font paths + `fc-match`, and Windows, or set via `--font`),
  vector chevrons, and the 4-color Gemini sparkle. Measures strings dynamically to center text
  optically, scales and truncates long `--greeting` text within window margins, and truncates long
  `--model` and `--effort` labels before they collide with `Turbo` and the mic button.
- **Public-safe defaults:** `--greeting "Good to see you. What's next?"`,
  `--model "Gemini 2.5 Pro"`, `--effort "Medium"`, `--fps 16` (`1..100`), `--colors 256` (`2-256`),
  `--max-mb 15.0`.

## Usage

Regenerate frames specifically for the GIF loop length (`144` frames @ `16 fps` = `9.0s`, or `96`
frames @ `12 fps` = `8.0s` for a smaller mobile-friendly file; never truncate a longer loop):

```bash
python3 "$SKILL_DIR/scripts/frame_showcase_gif.py" \
  --frames-dir "$SCRATCH/gif_frames" \
  --theme "$PLUGIN_DIR/themes/<id>.json" \
  --out "/path/to/showcase.gif" \
  --fps 16 \
  --colors 256 \
  --max-mb 15.0 \
  --greeting "Good to see you. What's next?" \
  --model "Gemini 2.5 Pro" \
  --effort "Medium"
```

Pass `--font /path/to/font.ttf` (TTF or TTC) to override system font detection.

## Size, timing, and temp space notes

- **File size targets:** X web accepts up to `15 MiB`; X mobile prefers `<= 5 MiB`. If the GIF
  exceeds your target, lower `--colors` (for example `192` or `160`) or regenerate a `96`-frame @
  `12 fps` sequence.
- **GIF 10 ms delay quantization:** GIF stores frame delays in `10 ms` (centisecond) steps (max
  `100 fps`), so `16 fps` (`62.5 ms`/frame) quantizes across `10 ms` steps. Pick a divisor of `100`
  (`10`, `20`, or `25 fps`) when exact wall-clock loop duration matters.
- **Temporary disk space:** Before running two-pass `ffmpeg` (`palettegen`/`paletteuse`), the
  script writes intermediate lossless `1280x720` PNG frames (`compress_level=1`) into a temporary
  directory and removes them on exit. Keep a few hundred MiB of free temp space for `144`-frame
  exports (or set `TMPDIR` to a larger volume on tight disks).
