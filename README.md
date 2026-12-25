# Antigravity Theme Creator (`pixel-theme-studio`)

An Antigravity skill for building animated, high-bit pixel-art UI themes (color palette, syntax
highlighting, animated `.webp` Home wallpaper, and a quiet `.svg` Chat companion) plus an optional
simulated `1280x720` Antigravity Home showcase GIF for sharing on X or in a README.

![Rooftop Observatory Antigravity theme preview](docs/preview-rooftop-observatory.gif)

> **Note:** This repository ships the skill and tooling only, not pre-built third-party or
> franchise theme bundles. Use the skill locally to generate whatever personal themes you want.

## Install in Antigravity

Clone this repository and copy `skills/pixel-theme-studio/` into one of Antigravity's skill
directories:

```bash
git clone git@github.com:SeraphimSerapis/agy-theme-creator.git

# Global (available across all projects)
mkdir -p ~/.gemini/config/skills
cp -R agy-theme-creator/skills/pixel-theme-studio ~/.gemini/config/skills/pixel-theme-studio

# Or workspace-scoped (inside a specific repo)
mkdir -p .agents/skills
cp -R agy-theme-creator/skills/pixel-theme-studio .agents/skills/pixel-theme-studio
```

## Requirements

- **Antigravity** with its built-in `theme` skill (handles plugin registration) and `image-generator`
  (or supply your own `16:9` pixel-art base image).
- **Python 3.11+** with `pillow>=13.0` built with WebP and FreeType support (includes the Pillow
  13.0 security baseline; declared in [`pyproject.toml`](pyproject.toml)):
  ```bash
  python3 -m pip install "pillow>=13.0"
  ```
- **ffmpeg** with `palettegen` and `paletteuse` filters (only needed when exporting showcase GIFs).
- A loadable sans-serif system font, auto-detected on macOS, Linux (common font paths and
  `fc-match`), and Windows, or passed explicitly via `--font`.

## Usage

Once installed, ask Antigravity for an animated pixel-art theme:

- *"Create an animated 2026 pixel-art Blade Runner theme for Antigravity with rain and neon flicker."*
- *"Build a cozy rainy-train pixel-art Antigravity theme and export a framed GIF for X."*
- *"Make a dark cyberpunk rooftop pixel-art theme for Antigravity with a quiet chat wallpaper."*

The skill walks Antigravity through:
1. Locking the brief (scene, dark or light mode, surfaces, optional showcase GIF).
2. Generating and inspecting a `16:9` high-bit pixel-art base framed for Antigravity's Home fade mask.
3. Animating physical emitters (fire, sparks, rain, cloth in wind, plasma blades, lightning) into a
   seamless looping `.webp` (`<= 4 MiB`, encoded via Pillow so macOS `ffmpeg` builds without
   `libwebp` do not block you).
4. Writing the theme plugin under `~/.gemini/config/plugins/<dir>/` with a low-contrast Chat `.svg`,
   plus an optional `1280x720` simulated Home showcase GIF.
5. Running `validate_theme.py` to check plugin manifests, JSONC, IDs, `mode`, reserved preset
   labels, contrast (with fix hints), `syntax.*` colors, wallpaper and SVG rules, and asset size
   limits.
6. Visually inspecting contrasting frames before handing back the apply link.

## Repository layout

- [`skills/pixel-theme-studio/SKILL.md`](skills/pixel-theme-studio/SKILL.md): Skill entry point and step gates.
- [`skills/pixel-theme-studio/ANIMATION-RECIPES.md`](skills/pixel-theme-studio/ANIMATION-RECIPES.md): Seamless loop math and pixel-emitter recipes.
- [`skills/pixel-theme-studio/SHOWCASE-GIF.md`](skills/pixel-theme-studio/SHOWCASE-GIF.md): Guide for exporting simulated `1280x720` showcase GIFs.
- [`skills/pixel-theme-studio/scripts/`](skills/pixel-theme-studio/scripts/):
  - `_theme_utils.py`: Shared JSONC parser, hex color parsing, and numbered-frame loader.
  - `validate_theme.py`: Validates manifests, JSONC, duplicate IDs, `mode`, reserved labels,
    `background` and `card` contrast (with fix hints), `syntax.*` colors, wallpaper surfaces,
    `opacity`, and `rendering`, SVG XML safety and `prefers-reduced-motion` warnings, and asset
    size limits.
  - `encode_webp.py`: Atomic Pillow animated WebP encoder with exact cumulative frame timing.
  - `frame_showcase_gif.py`: Simulated `1280x720` Antigravity Home GIF framer matching the Home
    fade mask, with dark/light mode parity, frosted greeting pill, theme token fidelity, and
    dynamic font-metric layout.
- [`tests/test_pixel_theme_studio.py`](tests/test_pixel_theme_studio.py): Offline unit and seeded
  fuzz test suite.
- [`pyproject.toml`](pyproject.toml): Python `>=3.11`, `pillow>=13.0`, and `ruff` lint/format
  config.
- [`.github/workflows/ci.yml`](.github/workflows/ci.yml): Lightweight `ubuntu-latest` CI running
  `ruff`, `py_compile`, `--help` smoke checks, and `unittest` on Python 3.11.
- [`AGENTS.md`](AGENTS.md): Repository instructions for agents modifying this repo.

## Local checks

```bash
uvx ruff check .
uvx ruff format --check .
uv run --no-project --with "pillow>=13.0" python -W error -m unittest discover -s tests -v
```

## License

Released under the [MIT License](LICENSE).
