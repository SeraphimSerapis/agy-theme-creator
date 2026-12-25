# AGENTS.md

Repository instructions for agents working on `agy-theme-creator`.

## Purpose and layout

This repository publishes the Antigravity skill `pixel-theme-studio` for creating animated 2026
high-bit pixel-art Antigravity UI themes and optional simulated Home showcase GIFs.

- `skills/pixel-theme-studio/SKILL.md`: Primary workflow and completion gates.
- `skills/pixel-theme-studio/ANIMATION-RECIPES.md`: Disclosed animation math and emitter recipes.
- `skills/pixel-theme-studio/SHOWCASE-GIF.md`: Disclosed guide for simulated showcase GIF export.
- `skills/pixel-theme-studio/scripts/`: Reusable Python CLI helpers (`_theme_utils.py`,
  `validate_theme.py`, `encode_webp.py`, `frame_showcase_gif.py`).
- `tests/test_pixel_theme_studio.py`: Unit test suite covering JSONC parsing, theme validation,
  WebP encoding, and showcase GIF rendering.
- `docs/preview-rooftop-observatory.gif`: Example preview embedded in `README.md`.
- `pyproject.toml`: Python `>=3.11`, `pillow>=13.0`, and `ruff` configuration.
- `.github/workflows/ci.yml`: Lightweight `ubuntu-latest` CI workflow.

## Guardrails

- **Do not commit theme bundles.** This repository ships the skill and scripts only. Keep
  generated theme plugins (`~/.gemini/config/plugins/<dir>/`) and copyrighted theme assets out of
  Git.
- **Keep paths working-directory independent.** Skill docs must invoke bundled scripts via
  `"$SKILL_DIR/scripts/..."` rather than relative `scripts/...` paths.
- **Stay aligned with Antigravity's built-in `theme` skill.** Theme JSON files use JSONC, core
  seeds are opaque `#rgb` or `#rrggbb`, extra seeds allow `#rrggbbaa`, SVG wallpapers must be
  UTF-8 XML without `DOCTYPE` (`<= 512 KiB`), and raster/animated WebP wallpapers must stay
  `<= 4 MiB`.
- **Keep showcase defaults public-safe.** Default `--greeting`, `--model`, and `--effort` values in
  `frame_showcase_gif.py` must not contain personal names or unreleased model codenames.

## Verification

Before committing changes to `skills/pixel-theme-studio/scripts/` or `tests/`, verify locally:

```bash
uvx ruff check .
uvx ruff format --check .
python3 -m py_compile skills/pixel-theme-studio/scripts/*.py
uv run --no-project --with "pillow>=13.0" python -W error -m unittest discover -s tests -v
python3 skills/pixel-theme-studio/scripts/validate_theme.py --help
python3 skills/pixel-theme-studio/scripts/encode_webp.py --help
python3 skills/pixel-theme-studio/scripts/frame_showcase_gif.py --help
```

When changing `skills/pixel-theme-studio/scripts/`, add or update tests in
`tests/test_pixel_theme_studio.py` covering JSONC parsing, `#rgb` / `#rrggbbaa` color handling,
duplicate IDs and reserved labels, contrast checks against both `background` and `card`, SVG and
wallpaper checks, numeric frame ordering, cumulative WebP frame timing, and showcase GIF rendering.
