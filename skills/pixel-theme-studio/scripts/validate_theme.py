#!/usr/bin/env python3
"""Validate an Antigravity theme plugin: manifest, JSONC, colors, contrast, SVG XML, and size limits."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, UnidentifiedImageError

sys.path.insert(0, str(Path(__file__).parent))
from _theme_utils import CORE_SEEDS, composite_over, load_jsonc, parse_hex_color

RESERVED_BOTH = {"Default", "Catppuccin", "Everforest", "Gruvbox Material"}
RESERVED_LIGHT = {"Default Light", "Legacy Light", "One Light", "Solarized Light"}
RESERVED_DARK = {
    "Default Dark",
    "Legacy Dark",
    "Dracula",
    "Monokai",
    "Nord",
    "One Dark Pro",
    "Solarized Dark",
    "Tokyo Night",
    "Vesper",
}
ALLOWED_WALLPAPER_SURFACES = {"home", "chat", "chatColumn"}
ALLOWED_RENDERING = {"auto", "pixelated"}
RASTER_FORMATS = {".webp": "WEBP", ".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG"}
SMIL_ANIMATION_TAGS = {"animate", "animatetransform", "animatemotion", "animatecolor"}
MAX_THEMES_PER_PLUGIN = 32
MAX_SVG_BYTES = 512 * 1024
MAX_RASTER_BYTES = 4 * 1024 * 1024
MAX_THEME_BYTES = 64 * 1024
DTD_RE = re.compile(r"<!DOCTYPE\b", re.IGNORECASE)
CSS_KEYFRAMES_RE = re.compile(r"@keyframes\b", re.IGNORECASE)
REDUCED_MOTION_RE = re.compile(r"prefers-reduced-motion", re.IGNORECASE)


@dataclass
class ValidationStats:
    themes_checked: int = 0
    themes_passed: int = 0
    warnings: int = 0
    failures: int = 0


def rel_lum(rgb: tuple[int, int, int]) -> float:
    def lin(c: int) -> float:
        f = c / 255.0
        return f / 12.92 if f <= 0.03928 else ((f + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(rgb[0]) + 0.7152 * lin(rgb[1]) + 0.0722 * lin(rgb[2])


def contrast_ratio(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> float:
    l1, l2 = rel_lum(c1), rel_lum(c2)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def format_hex(rgb: tuple[int, int, int]) -> str:
    return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"


def _describe_color(raw: str | None, effective_rgb: tuple[int, int, int]) -> str:
    eff = format_hex(effective_rgb)
    if isinstance(raw, str):
        cleaned = raw.strip()
        if cleaned and cleaned.lower() != eff:
            return f"{cleaned} -> {eff}"
    return eff


def _contrast_fix_hint(fg_rgb: tuple[int, int, int], surface_rgb: tuple[int, int, int], req: float) -> str:
    fg_lum = rel_lum(fg_rgb)
    surf_lum = rel_lum(surface_rgb)
    max_lighter = (1.0 + 0.05) / (surf_lum + 0.05)
    max_darker = (surf_lum + 0.05) / 0.05

    if fg_lum > surf_lum:
        if max_lighter >= req or max_darker < req:
            direction = "lighten foreground or darken surface"
        else:
            direction = "darken foreground or darken surface"
    else:
        if max_darker >= req and (fg_lum < surf_lum or max_darker >= max_lighter):
            direction = "darken foreground or lighten surface"
        else:
            direction = "lighten foreground or darken surface"
    return f"{direction} to reach >= {req}:1"


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _svg_has_animation(root: ET.Element) -> bool:
    for el in root.iter():
        local = _local_tag(el.tag)
        if local in SMIL_ANIMATION_TAGS:
            return True
        if local == "style" and CSS_KEYFRAMES_RE.search("".join(el.itertext())):
            return True
    return False


def _validate_theme_file(
    *,
    plugin_dir: Path,
    plugin_root: Path,
    tf: Path,
    seen_ids: dict[str, str],
    seen_mode_labels: dict[tuple[str, str], str],
    require_animated_home: bool,
    record_fail: Callable[[str], None],
    record_warn: Callable[[str], None],
) -> None:
    try:
        resolved_tf = tf.resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        record_fail(f"FAIL {plugin_dir} / {tf.name}: cannot resolve theme file ({exc})")
        return
    if not resolved_tf.is_file() or not resolved_tf.is_relative_to(plugin_root):
        record_fail(f"FAIL {plugin_dir} / {tf.name}: missing or escapes plugin root")
        return
    try:
        tf_size = resolved_tf.stat().st_size
    except OSError as exc:
        record_fail(f"FAIL {plugin_dir} / {tf.name}: cannot stat theme file ({exc})")
        return
    if tf_size > MAX_THEME_BYTES:
        record_fail(f"FAIL {plugin_dir} / {tf.name}: exceeds 64 KiB limit ({tf_size} bytes)")
        return

    try:
        theme = load_jsonc(resolved_tf)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        err_text = str(exc)
        if err_text.startswith(f"{tf.name}:"):
            record_fail(f"FAIL {plugin_dir} / {err_text}")
        else:
            record_fail(f"FAIL {plugin_dir} / {tf.name}: {err_text}")
        return
    if not isinstance(theme, dict):
        record_fail(f"FAIL {plugin_dir} / {tf.name}: root must be a JSON object")
        return

    # Antigravity fallback chain: id -> filename stem; label -> id (trimmed)
    raw_id = theme.get("id")
    theme_id = raw_id.strip() if isinstance(raw_id, str) and raw_id.strip() else tf.stem
    raw_label = theme.get("label")
    label = raw_label.strip() if isinstance(raw_label, str) and raw_label.strip() else theme_id

    if "mode" not in theme:
        mode = "dark"
        mode_valid = True
    else:
        raw_mode = theme["mode"]
        if isinstance(raw_mode, str) and raw_mode.strip().lower() in {"dark", "light"}:
            mode = raw_mode.strip().lower()
            mode_valid = True
        else:
            mode = "dark"
            mode_valid = False

    mode_display = mode if mode_valid else f"{theme['mode']!r} [invalid]"
    print(f"=== {plugin_dir} / {tf.name} (id={theme_id}, label={label}, mode={mode_display}) ===")

    if not mode_valid:
        record_fail(f"  FAIL mode={theme['mode']!r}: must be 'dark' or 'light'")

    if theme_id in seen_ids:
        record_fail(
            f"  FAIL duplicate theme id '{theme_id}' (already defined in {seen_ids[theme_id]}); "
            "Antigravity ignores subsequent duplicate ids"
        )
    else:
        seen_ids[theme_id] = tf.name

    if mode_valid:
        ml_key = (mode, label)
        if ml_key in seen_mode_labels:
            record_warn(
                f"  WARN duplicate ({mode}, {label!r}) theme registration "
                f"(already defined in {seen_mode_labels[ml_key]})"
            )
        else:
            seen_mode_labels[ml_key] = tf.name

    reserved = RESERVED_BOTH | (RESERVED_LIGHT if mode == "light" else RESERVED_DARK)
    if label in reserved:
        record_fail(f"  FAIL label '{label}' is a reserved built-in Antigravity preset")

    seeds = theme.get("seeds")
    parsed_seeds: dict[str, tuple[int, int, int, int]] = {}
    if not isinstance(seeds, dict):
        record_fail("  FAIL 'seeds' must be an object with at least background, foreground, primary")
        seeds = {}
    else:
        # Require core seeds so empty `{}` themes cannot silently pass
        for req_key in ("background", "foreground", "primary"):
            if req_key not in seeds:
                record_fail(f"  FAIL missing required core seed '{req_key}'")

        # Parse and validate all declared seed colors
        for key, raw_val in seeds.items():
            allow_alpha = key not in CORE_SEEDS
            rgba = parse_hex_color(raw_val, allow_alpha=allow_alpha)
            if rgba is None:
                kind = "opaque #rgb/#rrggbb" if not allow_alpha else "#rgb/#rrggbb/#rrggbbaa"
                record_fail(f"  FAIL seeds.{key}={raw_val!r}: invalid color (expected {kind})")
            else:
                parsed_seeds[key] = rgba

    # Validate ALL declared syntax.* colors independently of background validity
    syntax = theme.get("syntax", {})
    parsed_syntax: dict[str, tuple[int, int, int, int]] = {}
    if not isinstance(syntax, dict):
        record_fail("  FAIL 'syntax' must be an object")
        syntax = {}
    else:
        for syn_key, syn_val in syntax.items():
            s_rgba = parse_hex_color(syn_val, allow_alpha=True)
            if s_rgba is None:
                record_fail(f"  FAIL syntax.{syn_key}={syn_val!r}: invalid color (expected #rgb/#rrggbb/#rrggbbaa)")
            else:
                parsed_syntax[syn_key] = s_rgba

    bg_rgba = parsed_seeds.get("background")
    if bg_rgba is not None:
        bg_rgb = bg_rgba[:3]
        bg_raw = seeds["background"]
        card_rgba = parsed_seeds.get("card")
        if card_rgba is not None:
            card_rgb = composite_over(card_rgba, bg_rgb)
            card_raw = seeds["card"]
        else:
            card_rgb = bg_rgb
            card_raw = bg_raw

        def check_pair(
            name: str,
            fg_rgba: tuple[int, int, int, int] | None,
            fg_raw: str | None,
            surface: tuple[int, int, int],
            surface_raw: str | None,
            req: float,
        ) -> None:
            if fg_rgba is None:
                print(f"  SKIP {name}: token not set")
                return
            eff_fg = composite_over(fg_rgba, surface)
            ratio = contrast_ratio(eff_fg, surface)
            if ratio >= req:
                print(f"  PASS {name}: {ratio:.2f}:1 (req >= {req}:1)")
            else:
                fg_desc = _describe_color(fg_raw, eff_fg)
                surf_desc = _describe_color(surface_raw, surface)
                hint = _contrast_fix_hint(eff_fg, surface, req)
                record_fail(f"  FAIL {name}: {ratio:.2f}:1 (req >= {req}:1; fg={fg_desc}, surface={surf_desc}; {hint})")

        # Evaluate against both background and card per Antigravity theme spec
        check_pair(
            "foreground / background", parsed_seeds.get("foreground"), seeds.get("foreground"), bg_rgb, bg_raw, 4.5
        )
        check_pair(
            "foreground / card", parsed_seeds.get("foreground"), seeds.get("foreground"), card_rgb, card_raw, 4.5
        )
        if "primary" in parsed_seeds and "primaryForeground" in parsed_seeds:
            check_pair(
                "primaryForeground / primary",
                parsed_seeds["primaryForeground"],
                seeds["primaryForeground"],
                parsed_seeds["primary"][:3],
                seeds["primary"],
                4.5,
            )
        for tok in ("codeForeground", "link", "success", "warning", "error"):
            if tok in parsed_seeds:
                check_pair(f"{tok} / background", parsed_seeds[tok], seeds[tok], bg_rgb, bg_raw, 3.0)
                check_pair(f"{tok} / card", parsed_seeds[tok], seeds[tok], card_rgb, card_raw, 3.0)
        if "comment" in parsed_syntax:
            check_pair("syntax.comment / background", parsed_syntax["comment"], syntax["comment"], bg_rgb, bg_raw, 3.0)
            check_pair("syntax.comment / card", parsed_syntax["comment"], syntax["comment"], card_rgb, card_raw, 3.0)

    wallpapers = theme.get("wallpapers", {})
    if not isinstance(wallpapers, dict):
        record_fail("  FAIL 'wallpapers' must be an object")
        wallpapers = {}

    if require_animated_home and "home" not in wallpapers:
        record_fail("  FAIL --require-animated-home: missing wallpapers.home")

    for surf, cfg in wallpapers.items():
        if surf not in ALLOWED_WALLPAPER_SURFACES:
            allowed_str = ", ".join(sorted(ALLOWED_WALLPAPER_SURFACES))
            record_warn(f"  WARN wallpapers.{surf}: unknown surface (expected one of: {allowed_str})")
        if not isinstance(cfg, dict):
            record_fail(f"  FAIL wallpapers.{surf}: must be an object")
            continue

        if "opacity" in cfg:
            opacity = cfg["opacity"]
            if (
                isinstance(opacity, bool)
                or not isinstance(opacity, (int, float))
                or not math.isfinite(opacity)
                or not (0 < opacity <= 1)
            ):
                record_fail(f"  FAIL wallpapers.{surf}: opacity={opacity!r} must be a finite number in (0, 1]")
            elif require_animated_home and surf == "home" and opacity != 1:
                record_warn(
                    f"  WARN wallpapers.home: opacity={opacity!r} (recommended: 1 for animated Home wallpapers)"
                )

        rendering_valid = True
        if "rendering" in cfg:
            rendering = cfg["rendering"]
            if not isinstance(rendering, str) or rendering not in ALLOWED_RENDERING:
                record_fail(f"  FAIL wallpapers.{surf}: rendering={rendering!r} must be 'auto' or 'pixelated'")
                rendering_valid = False

        src = cfg.get("src")
        if not isinstance(src, str) or not src.strip():
            record_fail(f"  FAIL wallpapers.{surf}: missing string 'src'")
            continue
        src_path = Path(src)
        if src_path.is_absolute():
            record_fail(f"  FAIL wallpapers.{surf}: 'src' must be a relative path inside the plugin (got {src!r})")
            continue
        try:
            asset = (plugin_dir / src_path).resolve(strict=True)
        except (OSError, RuntimeError, ValueError) as exc:
            record_fail(f"  FAIL wallpapers.{surf}: missing or unreadable asset {src!r} ({exc})")
            continue
        if not asset.is_file() or not asset.is_relative_to(plugin_root):
            record_fail(f"  FAIL wallpapers.{surf}: missing or escapes plugin root ({src!r})")
            continue

        try:
            sz = asset.stat().st_size
        except OSError as exc:
            record_fail(f"  FAIL wallpapers.{surf}: cannot stat asset {src!r} ({exc})")
            continue

        ext = asset.suffix.lower()
        if ext == ".svg":
            if sz > MAX_SVG_BYTES:
                record_fail(f"  FAIL wallpapers.{surf}: SVG {sz} bytes exceeds 512 KiB limit")
                continue
            try:
                text = asset.read_bytes().decode("utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                record_fail(f"  FAIL wallpapers.{surf}: SVG must be readable UTF-8 ({exc})")
                continue
            if DTD_RE.search(text):
                record_fail(f"  FAIL wallpapers.{surf}: SVG must not declare a DOCTYPE/DTD")
                continue
            try:
                root = ET.fromstring(text)
            except ET.ParseError as exc:
                record_fail(f"  FAIL wallpapers.{surf}: invalid SVG XML ({exc})")
                continue
            if root.tag != "{http://www.w3.org/2000/svg}svg":
                record_fail(f"  FAIL wallpapers.{surf}: root element must be <svg xmlns='http://www.w3.org/2000/svg'>")
                continue
            if _svg_has_animation(root) and not REDUCED_MOTION_RE.search(text):
                record_warn(
                    f"  WARN wallpapers.{surf}: animated SVG lacks prefers-reduced-motion handling "
                    "(add '@media (prefers-reduced-motion: reduce)' to pause/disable animations)"
                )
            if require_animated_home and surf == "home":
                record_fail("  FAIL wallpapers.home: expected animated .webp (got .svg)")
                continue
            print(f"  PASS wallpapers.{surf}: SVG OK ({sz} bytes)")
        elif ext in RASTER_FORMATS:
            if sz > MAX_RASTER_BYTES:
                record_fail(f"  FAIL wallpapers.{surf}: raster {sz} bytes exceeds 4 MiB limit")
                continue
            expected_fmt = RASTER_FORMATS[ext]
            try:
                with Image.open(asset, formats=[expected_fmt]) as im:
                    im.load()
                    anim = getattr(im, "is_animated", False)
                    nfr = getattr(im, "n_frames", 1)
                    size = im.size
            except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
                record_fail(f"  FAIL wallpapers.{surf}: unreadable or unsafe image ({exc})")
                continue
            if require_animated_home and surf == "home":
                if ext != ".webp" or not anim:
                    record_fail(f"  FAIL wallpapers.home: expected animated .webp (got {ext}, animated={anim})")
                    continue
                if cfg.get("rendering") != "pixelated":
                    if rendering_valid:
                        record_fail(
                            f"  FAIL wallpapers.home: expected rendering='pixelated' (got {cfg.get('rendering')!r})"
                        )
                    continue
            print(f"  PASS wallpapers.{surf}: {ext} {size} animated={anim} frames={nfr} ({sz / (1024 * 1024):.2f} MiB)")
        else:
            record_fail(f"  FAIL wallpapers.{surf}: unsupported format '{ext}'")


def validate_plugin(
    plugin_dir: Path,
    *,
    require_animated_home: bool = False,
    stats: ValidationStats | None = None,
) -> bool:
    if stats is None:
        stats = ValidationStats()
    initial_failures = stats.failures

    def record_fail(msg: str) -> None:
        stats.failures += 1
        print(msg)

    def record_warn(msg: str) -> None:
        stats.warnings += 1
        print(msg)

    try:
        plugin_root = plugin_dir.resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        record_fail(f"FAIL {plugin_dir}: cannot resolve plugin directory ({exc})")
        return False
    if not plugin_root.is_dir():
        record_fail(f"FAIL {plugin_dir}: plugin path is not a directory")
        return False

    manifest_path = plugin_dir / "plugin.json"
    try:
        resolved_manifest = manifest_path.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        record_fail(f"FAIL missing {manifest_path}")
        return False
    if not resolved_manifest.is_file() or not resolved_manifest.is_relative_to(plugin_root):
        record_fail(f"FAIL {manifest_path}: missing or escapes plugin root")
        return False

    try:
        manifest = json.loads(resolved_manifest.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        record_fail(f"FAIL {manifest_path}: {exc}")
        return False

    if not isinstance(manifest, dict) or not isinstance(manifest.get("name"), str) or not manifest["name"].strip():
        record_fail(f"FAIL {manifest_path}: must be an object with a non-empty string 'name'")

    themes_dir = plugin_dir / "themes"
    try:
        theme_files = sorted(themes_dir.glob("*.json")) if themes_dir.is_dir() else []
    except OSError as exc:
        record_fail(f"FAIL {themes_dir}: cannot list theme files ({exc})")
        return False
    if not theme_files:
        record_fail(f"FAIL no themes/*.json in {plugin_dir}")
        return False
    if len(theme_files) > MAX_THEMES_PER_PLUGIN:
        record_fail(
            f"FAIL {plugin_dir}: {len(theme_files)} themes found; "
            f"Antigravity supports at most {MAX_THEMES_PER_PLUGIN} per plugin"
        )

    seen_ids: dict[str, str] = {}
    seen_mode_labels: dict[tuple[str, str], str] = {}
    for tf in theme_files:
        stats.themes_checked += 1
        failures_before = stats.failures
        _validate_theme_file(
            plugin_dir=plugin_dir,
            plugin_root=plugin_root,
            tf=tf,
            seen_ids=seen_ids,
            seen_mode_labels=seen_mode_labels,
            require_animated_home=require_animated_home,
            record_fail=record_fail,
            record_warn=record_warn,
        )
        if stats.failures == failures_before:
            stats.themes_passed += 1

    return stats.failures == initial_failures


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate Antigravity theme plugin(s).")
    ap.add_argument("plugins", nargs="+", type=Path, help="Plugin directory path(s)")
    ap.add_argument(
        "--require-animated-home",
        action="store_true",
        help="Require an animated .webp Home wallpaper with rendering='pixelated'",
    )
    args = ap.parse_args()

    stats = ValidationStats()
    all_ok = True
    for plugin_dir in args.plugins:
        if not validate_plugin(
            plugin_dir.expanduser(),
            require_animated_home=args.require_animated_home,
            stats=stats,
        ):
            all_ok = False
    print(
        f"Summary: {stats.themes_checked} theme(s) checked, {stats.themes_passed} passed, "
        f"{stats.warnings} warning(s), {stats.failures} failure(s)"
    )
    print("ALL VALIDATIONS PASSED" if all_ok else "VALIDATION FAILED")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
