#!/usr/bin/env python3
"""Wrap numbered frame_<digits>.png files inside a simulated 1280x720 Antigravity Home showcase GIF."""

from __future__ import annotations

import argparse
import math
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, UnidentifiedImageError

sys.path.insert(0, str(Path(__file__).parent))
from _theme_utils import composite_over, list_numbered_frames, load_jsonc, parse_hex_color

CANVAS_W, CANVAS_H = 1280, 720
WIN_W, WIN_H = 1184, 648
WIN_X = (CANVAS_W - WIN_W) // 2
WIN_Y = (CANVAS_H - WIN_H) // 2
WIN_R = 16
RESAMPLE_LANCZOS = getattr(Image, "Resampling", Image).LANCZOS
RESAMPLE_NEAREST = getattr(Image, "Resampling", Image).NEAREST
RESAMPLE_BOX = getattr(Image, "Resampling", Image).BOX

SIDEBAR_X, SIDEBAR_Y = 92, 14
SIDEBAR_W, SIDEBAR_H = 16, 12
SIDEBAR_SAMPLE_PAD = 4


@dataclass(frozen=True)
class ThemePalette:
    is_light: bool
    bg: tuple[int, int, int]
    card: tuple[int, int, int]
    recessed: tuple[int, int, int]
    fg: tuple[int, int, int]
    muted: tuple[int, int, int]
    placeholder: tuple[int, int, int]
    home_glow_rgb: tuple[int, int, int]
    home_glow_alpha_scale: float
    window_border: tuple[int, int, int, int]
    card_border: tuple[int, int, int, int]
    pill_border: tuple[int, int, int, int]
    input_border: tuple[int, int, int, int]
    shadow_rgb: tuple[int, int, int]
    voice_icon_fg: tuple[int, int, int]


def rel_lum(rgb: tuple[int, int, int]) -> float:
    def lin(c: int) -> float:
        f = c / 255.0
        return f / 12.92 if f <= 0.03928 else ((f + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(rgb[0]) + 0.7152 * lin(rgb[1]) + 0.0722 * lin(rgb[2])


def contrast_ratio(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> float:
    l1, l2 = rel_lum(c1), rel_lum(c2)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def lerp_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    u = max(0.0, min(1.0, t))
    return (
        round(a[0] + (b[0] - a[0]) * u),
        round(a[1] + (b[1] - a[1]) * u),
        round(a[2] + (b[2] - a[2]) * u),
    )


def _max_channel_diff(a: tuple[int, int, int], b: tuple[int, int, int]) -> int:
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]), abs(a[2] - b[2]))


def resolve_is_light(theme: dict[str, object], bg: tuple[int, int, int]) -> bool:
    raw_mode = theme.get("mode")
    if isinstance(raw_mode, str):
        norm = raw_mode.strip().lower()
        if norm == "light":
            return True
        if norm == "dark":
            return False
    return rel_lum(bg) > 0.35


def compute_recessed_surface(
    card: tuple[int, int, int],
    bg: tuple[int, int, int],
    fg: tuple[int, int, int],
    is_light: bool,
) -> tuple[int, int, int]:
    """Derive a cleanly distinct recessed input surface even for #000000 or #ffffff cards."""
    if is_light:
        if rel_lum(bg) < rel_lum(card) - 0.025:
            cand = lerp_rgb(card, bg, 0.72)
            cand = lerp_rgb(cand, fg, 0.035)
        else:
            cand = lerp_rgb(card, fg, 0.06)
        if _max_channel_diff(cand, card) < 12:
            cand = lerp_rgb(card, fg, 0.065)
        return cand

    # Dark mode
    if max(card) < 22:
        # Near-black card: subtly lift toward fg so the input box does not clip to solid black
        return lerp_rgb(card, fg, 0.06)
    if rel_lum(bg) < rel_lum(card) - 0.003:
        cand = lerp_rgb(card, bg, 0.72)
    else:
        cand = lerp_rgb(card, (0, 0, 0), 0.28)
    if _max_channel_diff(cand, card) < 8:
        cand = lerp_rgb(card, (0, 0, 0), 0.32) if max(card) >= 26 else lerp_rgb(card, fg, 0.06)
    return cand


def compute_muted_color(
    fg: tuple[int, int, int],
    card: tuple[int, int, int],
    recessed: tuple[int, int, int],
    is_light: bool,
) -> tuple[int, int, int]:
    """Blend fg toward card for hue-tinted muted controls while keeping >= 4.7:1 contrast."""
    target_t = 0.34 if is_light else 0.36
    min_ratio = 4.7
    fg_min = min(contrast_ratio(fg, card), contrast_ratio(fg, recessed))
    if fg_min < min_ratio:
        return lerp_rgb(fg, card, 0.16)

    cand = lerp_rgb(fg, card, target_t)
    if min(contrast_ratio(cand, card), contrast_ratio(cand, recessed)) >= min_ratio:
        return cand

    lo, hi = 0.0, target_t
    best = fg
    for _ in range(12):
        mid = (lo + hi) * 0.5
        c = lerp_rgb(fg, card, mid)
        if min(contrast_ratio(c, card), contrast_ratio(c, recessed)) >= min_ratio:
            best = c
            lo = mid
        else:
            hi = mid
    return best


def compute_placeholder_color(
    fg: tuple[int, int, int],
    recessed: tuple[int, int, int],
    is_light: bool,
) -> tuple[int, int, int]:
    """Blend fg toward recessed input surface for softer yet clearly legible placeholder text."""
    target_t = 0.44 if is_light else 0.48
    min_ratio = 3.6
    if contrast_ratio(fg, recessed) < min_ratio:
        return lerp_rgb(fg, recessed, 0.22)
    cand = lerp_rgb(fg, recessed, target_t)
    if contrast_ratio(cand, recessed) >= min_ratio:
        return cand
    lo, hi = 0.0, target_t
    best = fg
    for _ in range(10):
        mid = (lo + hi) * 0.5
        c = lerp_rgb(fg, recessed, mid)
        if contrast_ratio(c, recessed) >= min_ratio:
            best = c
            lo = mid
        else:
            hi = mid
    return best


def _resolve_border_rgba(
    token: tuple[int, int, int, int] | None,
    fallback_rgb: tuple[int, int, int],
    opaque_alpha: int,
    fallback_alpha: int,
) -> tuple[int, int, int, int]:
    if token is None:
        return (*fallback_rgb, fallback_alpha)
    if token[3] < 255:
        return token
    return (token[0], token[1], token[2], opaque_alpha)


def resolve_theme_palette(theme: dict[str, object]) -> ThemePalette:
    seeds = theme.get("seeds", {}) if isinstance(theme.get("seeds"), dict) else {}
    raw_mode = theme.get("mode")
    mode_hint_light = isinstance(raw_mode, str) and raw_mode.strip().lower() == "light"

    default_bg = (246, 244, 240, 255) if mode_hint_light else (15, 17, 26, 255)
    bg_rgba = parse_hex_color(seeds.get("background"), allow_alpha=False) or default_bg
    bg = bg_rgba[:3]
    is_light = resolve_is_light(theme, bg)

    default_fg = (28, 32, 44, 255) if is_light else (238, 242, 247, 255)
    fg_rgba = parse_hex_color(seeds.get("foreground"), allow_alpha=False) or default_fg
    fg = fg_rgba[:3]

    default_acc = (59, 130, 246, 255) if is_light else (114, 174, 248, 255)
    acc_rgba = parse_hex_color(seeds.get("primary"), allow_alpha=False) or default_acc
    accent = acc_rgba[:3]

    card_rgba = parse_hex_color(seeds.get("card"), allow_alpha=True)
    card = composite_over(card_rgba, bg) if card_rgba is not None else bg

    recessed = compute_recessed_surface(card, bg, fg, is_light)
    muted = compute_muted_color(fg, card, recessed, is_light)
    placeholder = compute_placeholder_color(fg, recessed, is_light)

    glow_rgba = parse_hex_color(seeds.get("homeGlow"), allow_alpha=True)
    if glow_rgba is not None:
        home_glow_rgb = glow_rgba[:3]
        home_glow_alpha_scale = max(0.45, glow_rgba[3] / 255.0)
    else:
        home_glow_rgb = accent
        home_glow_alpha_scale = 1.0

    border_rgba = parse_hex_color(seeds.get("border"), allow_alpha=True)
    card_border_rgba = parse_hex_color(seeds.get("cardBorder"), allow_alpha=True) or border_rgba

    window_border = _resolve_border_rgba(
        border_rgba,
        fg,
        opaque_alpha=185 if is_light else 190,
        fallback_alpha=38 if is_light else 46,
    )
    card_border = _resolve_border_rgba(
        card_border_rgba,
        fg,
        opaque_alpha=215 if is_light else 205,
        fallback_alpha=42 if is_light else 46,
    )
    pill_border = _resolve_border_rgba(
        card_border_rgba,
        fg,
        opaque_alpha=195 if is_light else 185,
        fallback_alpha=48 if is_light else 56,
    )
    input_border = _resolve_border_rgba(
        card_border_rgba,
        fg,
        opaque_alpha=145 if is_light else 125,
        fallback_alpha=30 if is_light else 32,
    )

    shadow_rgb = lerp_rgb((24, 28, 38), bg, 0.12) if is_light else (0, 0, 0)
    voice_icon_fg = card if contrast_ratio(fg, card) >= contrast_ratio(fg, bg) else bg

    return ThemePalette(
        is_light=is_light,
        bg=bg,
        card=card,
        recessed=recessed,
        fg=fg,
        muted=muted,
        placeholder=placeholder,
        home_glow_rgb=home_glow_rgb,
        home_glow_alpha_scale=home_glow_alpha_scale,
        window_border=window_border,
        card_border=card_border,
        pill_border=pill_border,
        input_border=input_border,
        shadow_rgb=shadow_rgb,
        voice_icon_fg=voice_icon_fg,
    )


def _load_font(font_path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(font_path, size)
    except OSError as exc:
        raise SystemExit(f"ERROR: failed to load font {font_path}: {exc}") from None


def _is_loadable_font(font_path: str) -> bool:
    try:
        ImageFont.truetype(font_path, 16)
        return True
    except OSError:
        return False


def find_system_font(explicit: Path | None = None) -> str:
    if explicit is not None:
        if not explicit.is_file():
            raise SystemExit(f"ERROR: --font path not found: {explicit}")
        _load_font(str(explicit), 16)
        return str(explicit)

    candidates = [
        # macOS
        "/System/Library/Fonts/SFNS.ttf",
        "/System/Library/Fonts/HelveticaNeue.ttc",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
        # Linux (DejaVu, Liberation, Noto, Ubuntu, FreeSans)
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/TTF/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        "/usr/share/fonts/liberation-sans/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/opentype/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
        "/usr/share/fonts/truetype/ubuntu/UbuntuSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        # Windows
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/calibri.ttf",
    ]
    windir = os.environ.get("WINDIR")
    if windir:
        for fname in ("segoeui.ttf", "arial.ttf", "calibri.ttf"):
            candidates.append(str(Path(windir) / "Fonts" / fname))

    for path in candidates:
        if Path(path).is_file() and _is_loadable_font(path):
            return path

    fc_match = shutil.which("fc-match")
    if fc_match is not None:
        try:
            res = subprocess.run(
                [fc_match, "-f", "%{file}\n", "sans-serif"],
                capture_output=True,
                text=True,
                check=False,
                timeout=5,
            )
            if res.returncode == 0:
                lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
                if lines and Path(lines[0]).is_file() and _is_loadable_font(lines[0]):
                    return lines[0]
        except (OSError, subprocess.SubprocessError):
            pass

    raise SystemExit("ERROR: No loadable sans-serif system font found; pass --font /path/to/font.ttf")


def _flatten_to_rgb(im: Image.Image, bg: tuple[int, int, int]) -> Image.Image:
    """Composite transparent frames (RGBA/LA/PA/palette transparency) over bg before RGB conversion."""
    has_alpha = (
        im.mode in ("RGBA", "LA", "PA", "RGBa", "La")
        or (im.mode == "P" and "transparency" in im.info)
        or ("A" in im.getbands())
    )
    if has_alpha:
        rgba = im.convert("RGBA")
        backdrop = Image.new("RGBA", rgba.size, (*bg, 255))
        return Image.alpha_composite(backdrop, rgba).convert("RGB")
    return im.convert("RGB")


def fit_object_cover(
    im: Image.Image,
    target_w: int,
    target_h: int,
    bg: tuple[int, int, int] = (0, 0, 0),
) -> Image.Image:
    """Composite alpha over bg, then scale and center-crop using nearest-neighbor to mirror CSS object-cover."""
    rgb = _flatten_to_rgb(im, bg)
    src_w, src_h = rgb.size
    scale = max(target_w / src_w, target_h / src_h)
    new_w = max(target_w, round(src_w * scale))
    new_h = max(target_h, round(src_h * scale))
    scaled = rgb.resize((new_w, new_h), RESAMPLE_NEAREST)
    left = (new_w - target_w) // 2
    top = (new_h - target_h) // 2
    return scaled.crop((left, top, left + target_w, top + target_h))


def build_stage(palette: ThemePalette) -> Image.Image:
    if palette.is_light:
        # Subtle darkened neutral stage with a whisper of glow tint so light windows separate cleanly
        base_rgb = lerp_rgb(palette.bg, (30, 34, 44), 0.085)
        base_rgb = lerp_rgb(base_rgb, palette.home_glow_rgb, 0.045)
    else:
        if max(palette.bg) < 12:
            base_rgb = (8, 9, 13)
        else:
            base_rgb = lerp_rgb(palette.bg, (0, 0, 0), 0.25)

    stage = Image.new("RGBA", (CANVAS_W, CANVAS_H), (*base_rgb, 255))

    glow = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    glow_a = round((34 if palette.is_light else 48) * palette.home_glow_alpha_scale)
    ImageDraw.Draw(glow).ellipse([200, -56, 1080, 420], fill=(*palette.home_glow_rgb, glow_a))
    stage = Image.alpha_composite(stage, glow.filter(ImageFilter.GaussianBlur(radius=94)))

    # Two-layer elevation shadow (soft ambient + crisp contact) tuned per mode
    ambient = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    amb_a = 46 if palette.is_light else 135
    ImageDraw.Draw(ambient).rounded_rectangle(
        [WIN_X - 5, WIN_Y + 12, WIN_X + WIN_W + 5, WIN_Y + WIN_H + 20],
        radius=WIN_R + 4,
        fill=(*palette.shadow_rgb, amb_a),
    )
    stage = Image.alpha_composite(stage, ambient.filter(ImageFilter.GaussianBlur(radius=22)))

    contact = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    con_a = 34 if palette.is_light else 105
    ImageDraw.Draw(contact).rounded_rectangle(
        [WIN_X, WIN_Y + 3, WIN_X + WIN_W, WIN_Y + WIN_H + 5],
        radius=WIN_R + 1,
        fill=(*palette.shadow_rgb, con_a),
    )
    return Image.alpha_composite(stage, contact.filter(ImageFilter.GaussianBlur(radius=5)))


def build_window_mask() -> Image.Image:
    m2 = Image.new("L", (WIN_W * 2, WIN_H * 2), 0)
    ImageDraw.Draw(m2).rounded_rectangle([0, 0, WIN_W * 2 - 1, WIN_H * 2 - 1], radius=WIN_R * 2, fill=255)
    return m2.resize((WIN_W, WIN_H), RESAMPLE_LANCZOS)


def build_antigravity_home_fade_mask() -> Image.Image:
    """Match Antigravity's documented Home vertical fade mask stops accurately."""
    stops = [
        (0.00, 1.00),
        (0.12, 1.00),
        (0.35, 0.60),
        (0.55, 0.25),
        (0.72, 0.07),
        (0.85, 0.00),
        (1.00, 0.00),
    ]
    col_vals: list[int] = []
    for y in range(WIN_H):
        frac = y / (WIN_H - 1)
        alpha = 0.0
        for i in range(len(stops) - 1):
            x0, a0 = stops[i]
            x1, a1 = stops[i + 1]
            if x0 <= frac <= x1:
                t = (frac - x0) / (x1 - x0) if x1 > x0 else 0.0
                alpha = a0 + (a1 - a0) * t
                break
        col_vals.append(round(alpha * 255))
    col = Image.new("L", (1, WIN_H))
    col.putdata(col_vals)
    return col.resize((WIN_W, WIN_H), RESAMPLE_NEAREST)


def _cap_center_offset(draw: ImageDraw.ImageDraw, font: ImageFont.FreeTypeFont) -> float:
    """Return vertical offset from anchor='lm' origin to the optical cap-height midpoint."""
    hb = draw.textbbox((0, 0), "H", font=font, anchor="lm")
    return (hb[1] + hb[3]) * 0.5


def _truncate_to_width(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_w: float,
    ellipsis: str = "…",
) -> str:
    clean = " ".join(text.splitlines()).strip()
    if not clean:
        return ""
    if draw.textlength(clean, font=font) <= max_w:
        return clean
    if max_w <= 0:
        return ""
    ell_w = draw.textlength(ellipsis, font=font)
    if ell_w > max_w:
        return ""
    lo, hi = 0, len(clean)
    best = ellipsis
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = clean[:mid].rstrip() + ellipsis
        if draw.textlength(cand, font=font) <= max_w:
            best = cand
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def _build_top_highlight_mask(w: int, h: int, r: int, fade_frac: float = 0.44) -> Image.Image:
    """Create a vertical fade mask clipped inside a rounded rectangle for subtle glass top sheen."""
    shape = Image.new("L", (w, h), 0)
    ImageDraw.Draw(shape).rounded_rectangle([2, 2, w - 3, h - 3], radius=max(1, r - 2), fill=255)
    fade_h = max(1, round(h * fade_frac))
    col_vals = [round(255 * ((1.0 - y / fade_h) ** 1.7)) if y < fade_h else 0 for y in range(h)]
    grad_col = Image.new("L", (1, h))
    grad_col.putdata(col_vals)
    grad = grad_col.resize((w, h), RESAMPLE_NEAREST)
    return ImageChops.multiply(shape, grad)


def build_sidebar_icon(color_rgba: tuple[int, int, int, int]) -> Image.Image:
    """Pre-render a crisp 2x-supersampled sidebar toggle icon sprite."""
    S = 2
    pad = SIDEBAR_SAMPLE_PAD
    w, h = SIDEBAR_W + pad * 2, SIDEBAR_H + pad * 2
    img = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    x0, y0 = pad * S, pad * S
    x1, y1 = x0 + SIDEBAR_W * S, y0 + SIDEBAR_H * S
    d.rounded_rectangle([x0, y0, x1, y1], radius=3 * S, outline=color_rgba, width=2)
    d.line([x0 + 5 * S, y0 + 2, x0 + 5 * S, y1 - 2], fill=color_rgba, width=2)
    return img.resize((w, h), RESAMPLE_LANCZOS)


def build_greeting_pill(
    palette: ThemePalette,
    greeting: str,
    font_path: str,
) -> tuple[tuple[int, int, int, int, int], Image.Image, Image.Image]:
    """Compute bounded greeting pill layout, anti-aliased mask, and frosted glass surface overlay."""
    S = 2
    max_pill_w = WIN_W - 128  # 64px minimum margin on each side
    pad_x = 24
    max_text_w = (max_pill_w - pad_x * 2) * S

    scratch = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    sd = ImageDraw.Draw(scratch)

    clean_greeting = " ".join(greeting.splitlines()).strip()
    font_greet: ImageFont.FreeTypeFont | None = None
    for sz in range(21, 14, -1):
        font_greet = _load_font(font_path, sz * S)
        if sd.textlength(clean_greeting, font=font_greet) <= max_text_w:
            break
    else:
        assert font_greet is not None
        clean_greeting = _truncate_to_width(sd, clean_greeting, font_greet, max_text_w)
    assert font_greet is not None

    tb = sd.textbbox((0, 0), clean_greeting, font=font_greet, anchor="lm") if clean_greeting else (0, 0, 0, 0)
    hb = sd.textbbox((0, 0), "H", font=font_greet, anchor="lm")
    cap_h = hb[3] - hb[1]
    cap_off = (hb[1] + hb[3]) * 0.5
    text_vis_w = max(0, tb[2] - tb[0])

    pill_w = min(max_pill_w, max(160, math.ceil(text_vis_w / S) + pad_x * 2))
    pill_h = max(44, round(cap_h / S) + 34)
    pill_r = 14
    pill_x = (WIN_W - pill_w) // 2
    pill_y = round(WIN_H * 0.67) - pill_h // 2

    w2, h2, r2 = pill_w * S, pill_h * S, pill_r * S

    # Anti-aliased pill silhouette mask at 1x
    mask2 = Image.new("L", (w2, h2), 0)
    ImageDraw.Draw(mask2).rounded_rectangle([0, 0, w2 - 1, h2 - 1], radius=r2, fill=255)
    pill_mask = mask2.resize((pill_w, pill_h), RESAMPLE_LANCZOS)

    # Frosted glass surface layer: translucent card tint + subtle top specular highlight + crisp border + text
    surf2 = Image.new("RGBA", (w2, h2), (0, 0, 0, 0))
    d = ImageDraw.Draw(surf2)
    tint_a = 186 if palette.is_light else 166
    d.rounded_rectangle([0, 0, w2 - 1, h2 - 1], radius=r2, fill=(*palette.card, tint_a))

    # Subtle top inner sheen + crisp top specular rim
    sheen_a = 54 if palette.is_light else 22
    sheen_layer = Image.new("RGBA", (w2, h2), (255, 255, 255, sheen_a))
    sheen_mask = _build_top_highlight_mask(w2, h2, r2, fade_frac=0.48)
    sheen_layer.putalpha(ImageChops.multiply(sheen_layer.getchannel("A"), sheen_mask))
    surf2 = Image.alpha_composite(surf2, sheen_layer)

    rim = Image.new("RGBA", (w2, h2), (0, 0, 0, 0))
    rim_a = 185 if palette.is_light else 56
    ImageDraw.Draw(rim).rounded_rectangle(
        [2, 2, w2 - 3, h2 - 3], radius=max(1, r2 - 2), outline=(255, 255, 255, rim_a), width=2
    )
    rim_mask = _build_top_highlight_mask(w2, h2, r2, fade_frac=0.32)
    rim.putalpha(ImageChops.multiply(rim.getchannel("A"), rim_mask))
    surf2 = Image.alpha_composite(surf2, rim)

    d = ImageDraw.Draw(surf2)
    d.rounded_rectangle([0, 0, w2 - 1, h2 - 1], radius=r2, outline=palette.pill_border, width=2)

    if clean_greeting:
        tx = (w2 - text_vis_w) * 0.5 - tb[0]
        ty = h2 * 0.5 - cap_off
        d.text((tx, ty), clean_greeting, font=font_greet, fill=(*palette.fg, 252), anchor="lm")

    pill_surface = surf2.resize((pill_w, pill_h), RESAMPLE_LANCZOS)
    return (pill_x, pill_y, pill_w, pill_h, pill_r), pill_mask, pill_surface


def apply_frosted_pill(
    win_rgba: Image.Image,
    win_rgb: Image.Image,
    pill_rect: tuple[int, int, int, int, int],
    pill_mask: Image.Image,
    pill_surface: Image.Image,
) -> None:
    """Blur the actual composited artwork behind the pill and composite the frosted glass surface."""
    px, py, pw, ph, _ = pill_rect
    pad = 24
    bx0 = max(0, px - pad)
    by0 = max(0, py - pad)
    bx1 = min(WIN_W, px + pw + pad)
    by1 = min(WIN_H, py + ph + pad)

    patch = win_rgb.crop((bx0, by0, bx1, by1)).filter(ImageFilter.GaussianBlur(radius=10))
    backdrop = patch.crop((px - bx0, py - by0, px - bx0 + pw, py - by0 + ph)).convert("RGBA")
    win_rgba.paste(backdrop, (px, py), pill_mask)
    win_rgba.alpha_composite(pill_surface, (px, py))


def _render_gemini_sparkle(radius_px: int) -> Image.Image:
    star_sz = radius_px * 2 + 2
    star_img = Image.new("RGBA", (star_sz, star_sz), (0, 0, 0, 0))
    spx = star_img.load()
    sc = radius_px + 1
    c_red, c_yel, c_grn, c_blu = (234, 67, 53), (251, 188, 4), (52, 168, 83), (66, 133, 244)
    for py in range(star_sz):
        for px_i in range(star_sz):
            nx, ny = (px_i - sc) / radius_px, (py - sc) / radius_px
            val = (abs(nx) ** 0.62) + (abs(ny) ** 0.62)
            if val <= 1.08:
                alpha = 255 if val <= 0.94 else round(255 * max(0.0, (1.08 - val) / 0.14))
                w_r = 1.0 / (math.hypot(nx, ny + 0.85) ** 2 + 0.18)
                w_y = 1.0 / (math.hypot(nx + 0.85, ny) ** 2 + 0.18)
                w_g = 1.0 / (math.hypot(nx, ny - 0.85) ** 2 + 0.18)
                w_b = 1.35 / (math.hypot(nx - 0.55, ny) ** 2 + 0.18)
                w_t = w_r + w_y + w_g + w_b
                spx[px_i, py] = (
                    round((c_red[0] * w_r + c_yel[0] * w_y + c_grn[0] * w_g + c_blu[0] * w_b) / w_t),
                    round((c_red[1] * w_r + c_yel[1] * w_y + c_grn[1] * w_g + c_blu[1] * w_b) / w_t),
                    round((c_red[2] * w_r + c_yel[2] * w_y + c_grn[2] * w_g + c_blu[2] * w_b) / w_t),
                    alpha,
                )
    return star_img


def _add_soft_elevation_shadow(
    base: Image.Image,
    rect: tuple[int, int, int, int],
    radius: int,
    shadow_rgb: tuple[int, int, int],
    is_light: bool,
    *,
    ambient_alpha: tuple[int, int],
    contact_alpha: tuple[int, int],
    ambient_blur: int = 16,
    contact_blur: int = 4,
) -> Image.Image:
    x0, y0, x1, y1 = rect
    amb = Image.new("RGBA", base.size, (0, 0, 0, 0))
    ImageDraw.Draw(amb).rounded_rectangle(
        [x0 - 2, y0 + 6, x1 + 2, y1 + 10],
        radius=radius + 2,
        fill=(*shadow_rgb, ambient_alpha[0] if is_light else ambient_alpha[1]),
    )
    out = Image.alpha_composite(base, amb.filter(ImageFilter.GaussianBlur(radius=ambient_blur)))

    con = Image.new("RGBA", base.size, (0, 0, 0, 0))
    ImageDraw.Draw(con).rounded_rectangle(
        [x0, y0 + 2, x1, y1 + 3],
        radius=radius,
        fill=(*shadow_rgb, contact_alpha[0] if is_light else contact_alpha[1]),
    )
    return Image.alpha_composite(out, con.filter(ImageFilter.GaussianBlur(radius=contact_blur)))


def build_ui_overlay(
    palette: ThemePalette,
    pill_rect: tuple[int, int, int, int, int],
    model_name: str,
    effort: str,
    font_path: str,
) -> Image.Image:
    """Build static window chrome, soft elevation shadows, and dynamic-metric composer overlay."""
    comp_w, comp_h = 640, 104
    comp_x = (WIN_W - comp_w) // 2
    comp_y = WIN_H - 124
    comp_r = 16

    # 1x soft shadows layer (underneath frosted pill and composer card)
    px, py, pw, ph, pr = pill_rect
    shadows = Image.new("RGBA", (WIN_W, WIN_H), (0, 0, 0, 0))
    shadows = _add_soft_elevation_shadow(
        shadows,
        (px, py, px + pw, py + ph),
        pr,
        palette.shadow_rgb,
        palette.is_light,
        ambient_alpha=(36, 108),
        contact_alpha=(24, 72),
        ambient_blur=14,
        contact_blur=4,
    )
    shadows = _add_soft_elevation_shadow(
        shadows,
        (comp_x, comp_y, comp_x + comp_w, comp_y + comp_h),
        comp_r,
        palette.shadow_rgb,
        palette.is_light,
        ambient_alpha=(40, 126),
        contact_alpha=(26, 84),
        ambient_blur=18,
        contact_blur=4,
    )

    # 2x supersampled crisp UI chrome + composer
    S = 2
    ov = Image.new("RGBA", (WIN_W * S, WIN_H * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    muted_rgba = (*palette.muted, 245)
    placeholder_rgba = (*palette.placeholder, 245)
    fg_rgba = (*palette.fg, 250)

    # Window border hairline
    d.rounded_rectangle([0, 0, WIN_W * S - 1, WIN_H * S - 1], radius=WIN_R * S, outline=palette.window_border, width=2)

    # macOS traffic lights (sidebar toggle icon is composited adaptively per frame)
    tl_y = 20 * S
    for idx, col in enumerate([(255, 95, 87, 242), (254, 188, 46, 242), (40, 200, 64, 242)]):
        cx = (22 + idx * 20) * S
        d.ellipse([cx - 6 * S, tl_y - 6 * S, cx + 6 * S, tl_y + 6 * S], fill=col, outline=(0, 0, 0, 32), width=1)

    # Composer card
    cx0, cy0, cw2, ch2 = comp_x * S, comp_y * S, comp_w * S, comp_h * S
    d.rounded_rectangle(
        [cx0, cy0, cx0 + cw2, cy0 + ch2],
        radius=comp_r * S,
        fill=(*palette.card, 250),
        outline=palette.card_border,
        width=2,
    )
    if not palette.is_light:
        # Subtle top inner highlight on dark composer card
        top_hl = Image.new("RGBA", (cw2, ch2), (0, 0, 0, 0))
        ImageDraw.Draw(top_hl).rounded_rectangle(
            [2, 2, cw2 - 3, ch2 - 3],
            radius=comp_r * S - 2,
            outline=(255, 255, 255, 26),
            width=2,
        )
        hl_mask = _build_top_highlight_mask(cw2, ch2, comp_r * S, fade_frac=0.28)
        top_hl.putalpha(ImageChops.multiply(top_hl.getchannel("A"), hl_mask))
        ov.alpha_composite(top_hl, (cx0, cy0))
        d = ImageDraw.Draw(ov)

    font_sm = _load_font(font_path, 12 * S)
    font_md = _load_font(font_path, 13 * S)
    cap_off_sm = _cap_center_offset(d, font_sm)
    cap_off_md = _cap_center_offset(d, font_md)

    def draw_chevron(cx_f: float, cy_f: float) -> None:
        cx_i, cy_i = round(cx_f), round(cy_f)
        d.line(
            [
                (cx_i - 3 * S, cy_i - round(1.5 * S)),
                (cx_i, cy_i + round(1.5 * S)),
                (cx_i + 3 * S, cy_i - round(1.5 * S)),
            ],
            fill=muted_rgba,
            width=2,
            joint="curve",
        )

    # Top row: dynamic flow inside the 32px composer header band
    top_cy = cy0 + 16.5 * S
    cursor_x = cx0 + 18.0 * S

    # Monitor icon centered on top_cy
    mx0 = round(cursor_x)
    my_top = round(top_cy - 5.5 * S)
    d.rounded_rectangle([mx0, my_top, mx0 + 13 * S, my_top + 9 * S], radius=2 * S, outline=muted_rgba, width=2)
    d.line(
        [mx0 + round(6.5 * S), my_top + 9 * S, mx0 + round(6.5 * S), my_top + round(11.5 * S)], fill=muted_rgba, width=2
    )
    d.line(
        [mx0 + round(3.5 * S), my_top + round(11.5 * S), mx0 + round(9.5 * S), my_top + round(11.5 * S)],
        fill=muted_rgba,
        width=2,
    )
    cursor_x += (13 + 7) * S

    for label in ("This computer", "No Project"):
        d.text((cursor_x, top_cy - cap_off_sm), label, font=font_sm, fill=muted_rgba, anchor="lm")
        cursor_x += d.textlength(label, font=font_sm) + 6 * S
        draw_chevron(cursor_x + 3 * S, top_cy + 0.5 * S)
        cursor_x += (6 + 18) * S

    # Recessed input surface
    in_x, in_y, in_w, in_h = cx0 + 6 * S, cy0 + 32 * S, cw2 - 12 * S, ch2 - 38 * S
    d.rounded_rectangle(
        [in_x, in_y, in_x + in_w, in_y + in_h],
        radius=12 * S,
        fill=(*palette.recessed, 252),
        outline=palette.input_border,
        width=2,
    )

    ph_cy = in_y + 18 * S
    d.text(
        (in_x + 14 * S, ph_cy - cap_off_md),
        "Ask anything, @ to mention, / for actions",
        font=font_md,
        fill=placeholder_rgba,
        anchor="lm",
    )

    # Bottom action row inside recessed input box
    bot_cy = in_y + 47 * S

    # 1) Measure & draw RIGHT controls first so left labels can never collide
    right_edge = in_x + in_w - 10 * S
    btn_r = 12 * S
    btn_cx = right_edge - btn_r
    btn_cy = round(bot_cy)
    d.ellipse([btn_cx - btn_r, btn_cy - btn_r, btn_cx + btn_r, btn_cy + btn_r], fill=fg_rgba)
    for off, hbar in [(-4.5, 4), (-1.5, 8), (1.5, 5), (4.5, 7)]:
        bx = round(btn_cx + off * S)
        half_h = round(hbar * S * 0.5)
        d.rounded_rectangle(
            [bx - 1, btn_cy - half_h, bx + 1, btn_cy + half_h], radius=1, fill=(*palette.voice_icon_fg, 255)
        )

    mic_cx = round((btn_cx - btn_r) - 14 * S - 5 * S)
    d.rounded_rectangle(
        [mic_cx - round(2.5 * S), btn_cy - 6 * S, mic_cx + round(2.5 * S), btn_cy + 1 * S],
        radius=round(2.5 * S),
        outline=muted_rgba,
        width=2,
    )
    d.arc(
        [mic_cx - round(4.5 * S), btn_cy - 3 * S, mic_cx + round(4.5 * S), btn_cy + 4 * S],
        start=0,
        end=180,
        fill=muted_rgba,
        width=2,
    )
    d.line([mic_cx, btn_cy + 4 * S, mic_cx, btn_cy + 7 * S], fill=muted_rgba, width=2)
    d.line([mic_cx - round(2.5 * S), btn_cy + 7 * S, mic_cx + round(2.5 * S), btn_cy + 7 * S], fill=muted_rgba, width=2)

    turbo_chev_cx = (mic_cx - 5 * S) - 14 * S - 3 * S
    draw_chevron(turbo_chev_cx, bot_cy + 0.5 * S)
    turbo_w = d.textlength("Turbo", font=font_sm)
    turbo_x = (turbo_chev_cx - 3 * S) - 6 * S - turbo_w
    d.text((turbo_x, bot_cy - cap_off_sm), "Turbo", font=font_sm, fill=muted_rgba, anchor="lm")

    # 2) Draw LEFT controls with dynamic overflow budget ending safely before "Turbo"
    plus_cx = in_x + 18 * S
    d.line([plus_cx - 5 * S, btn_cy, plus_cx + 5 * S, btn_cy], fill=muted_rgba, width=2)
    d.line([plus_cx, btn_cy - 5 * S, plus_cx, btn_cy + 5 * S], fill=muted_rgba, width=2)

    sr = 7 * S
    sparkle_cx = in_x + 40 * S
    star_img = _render_gemini_sparkle(sr)
    sc = sr + 1
    ov.alpha_composite(star_img, (sparkle_cx - sc, btn_cy - sc))
    d = ImageDraw.Draw(ov)

    left_text_x = float(sparkle_cx + sr + 8 * S)
    left_max_x = turbo_x - 18 * S

    clean_model = " ".join(model_name.splitlines()).strip()
    clean_effort = " ".join(effort.splitlines()).strip()
    chev_reserve = (6 + 6) * S  # 6px gap + 6px chevron width
    pair_gap = 8 * S if (clean_model and clean_effort) else 0.0
    text_budget = max(0.0, (left_max_x - left_text_x) - chev_reserve - pair_gap)

    raw_m_w = d.textlength(clean_model, font=font_sm) if clean_model else 0.0
    raw_e_w = d.textlength(clean_effort, font=font_sm) if clean_effort else 0.0

    if clean_model and clean_effort:
        if raw_m_w + raw_e_w <= text_budget:
            disp_model, disp_effort = clean_model, clean_effort
        else:
            effort_cap = min(raw_e_w, max(text_budget * 0.34, text_budget - raw_m_w))
            model_cap = max(0.0, text_budget - effort_cap)
            disp_model = _truncate_to_width(d, clean_model, font_sm, model_cap)
            rem_effort = max(0.0, text_budget - d.textlength(disp_model, font=font_sm))
            disp_effort = _truncate_to_width(d, clean_effort, font_sm, rem_effort)
    elif clean_model:
        disp_model = _truncate_to_width(d, clean_model, font_sm, text_budget)
        disp_effort = ""
    else:
        disp_model = ""
        disp_effort = _truncate_to_width(d, clean_effort, font_sm, text_budget)

    cur_x = left_text_x
    if disp_model:
        d.text((cur_x, bot_cy - cap_off_sm), disp_model, font=font_sm, fill=(*palette.fg, 245), anchor="lm")
        cur_x += d.textlength(disp_model, font=font_sm)
        if disp_effort:
            cur_x += pair_gap
    if disp_effort:
        d.text((cur_x, bot_cy - cap_off_sm), disp_effort, font=font_sm, fill=muted_rgba, anchor="lm")
        cur_x += d.textlength(disp_effort, font=font_sm)
    if disp_model or disp_effort:
        draw_chevron(cur_x + 6 * S + 3 * S, bot_cy + 0.5 * S)

    crisp_chrome = ov.resize((WIN_W, WIN_H), RESAMPLE_LANCZOS)
    return Image.alpha_composite(shadows, crisp_chrome)


def main() -> int:
    ap = argparse.ArgumentParser(description="Wrap frame_<digits>.png into a simulated 1280x720 Antigravity GIF.")
    ap.add_argument("--frames-dir", required=True, type=Path, help="Directory of frame_<digits>.png files")
    ap.add_argument("--theme", required=True, type=Path, help="Path to themes/<id>.json (JSONC supported)")
    ap.add_argument("--out", required=True, type=Path, help="Output .gif path")
    ap.add_argument("--fps", type=int, default=16, help="Frames per second in 1..100 (default: 16)")
    ap.add_argument("--colors", type=int, default=256, help="GIF palette size 2-256 (default: 256)")
    ap.add_argument("--max-mb", type=float, default=15.0, help="Max output GIF size in MiB (default: 15.0)")
    ap.add_argument("--font", type=Path, default=None, help="Optional explicit TTF/TTC font path")
    ap.add_argument("--greeting", default="Good to see you. What's next?", help="Greeting pill text")
    ap.add_argument("--model", default="Gemini 2.5 Pro", help="Model label in composer")
    ap.add_argument("--effort", default="Medium", help="Effort label in composer")
    args = ap.parse_args()

    if not (1 <= args.fps <= 100):
        raise SystemExit("ERROR: --fps must be in 1..100 (GIF frame delay maxes at 100 fps)")
    if not (2 <= args.colors <= 256):
        raise SystemExit("ERROR: --colors must be in 2..256")
    if not math.isfinite(args.max_mb) or args.max_mb <= 0 or not math.isfinite(args.max_mb * 1024 * 1024):
        raise SystemExit("ERROR: --max-mb must be a finite number > 0")
    if args.out.exists() and args.out.is_dir():
        raise SystemExit(f"ERROR: --out points to an existing directory: {args.out}")
    if not args.frames_dir.is_dir():
        raise SystemExit(f"ERROR: --frames-dir is not a directory: {args.frames_dir}")

    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is None:
        raise SystemExit(
            "ERROR: ffmpeg not found on PATH; install ffmpeg "
            "(for example 'brew install ffmpeg' on macOS or 'apt install ffmpeg' on Linux)"
        )

    try:
        theme = load_jsonc(args.theme)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise SystemExit(f"ERROR: failed to load theme {args.theme}: {exc}") from None
    if not isinstance(theme, dict):
        raise SystemExit(f"ERROR: {args.theme} must contain a JSON object")

    palette = resolve_theme_palette(theme)
    font_path = find_system_font(args.font)
    try:
        paths = list_numbered_frames(args.frames_dir)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"ERROR: {exc}") from None

    stage = build_stage(palette)
    win_mask = build_window_mask()
    fade_mask = build_antigravity_home_fade_mask()
    pill_rect, pill_mask, pill_surface = build_greeting_pill(palette, args.greeting, font_path)
    ui_overlay = build_ui_overlay(palette, pill_rect, args.model, args.effort, font_path)
    bg_solid = Image.new("RGB", (WIN_W, WIN_H), palette.bg)

    light_sb_rgb = palette.fg if rel_lum(palette.fg) > 0.55 else (242, 245, 250)
    dark_sb_rgb = palette.fg if rel_lum(palette.fg) < 0.25 else (28, 32, 44)
    sidebar_icon_light = build_sidebar_icon((*light_sb_rgb, 195))
    sidebar_icon_dark = build_sidebar_icon((*dark_sb_rgb, 185))
    sb_box = (
        SIDEBAR_X - SIDEBAR_SAMPLE_PAD,
        SIDEBAR_Y - SIDEBAR_SAMPLE_PAD,
        SIDEBAR_X + SIDEBAR_W + SIDEBAR_SAMPLE_PAD,
        SIDEBAR_Y + SIDEBAR_H + SIDEBAR_SAMPLE_PAD,
    )

    try:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_gif_name = tempfile.mkstemp(prefix=".tmp_gif_", suffix=".gif", dir=args.out.parent)
        os.close(fd)
    except OSError as exc:
        raise SystemExit(f"ERROR: cannot prepare output path {args.out}: {exc}") from None
    tmp_gif = Path(tmp_gif_name)

    expected_size: tuple[int, int] | None = None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            for idx, p in enumerate(paths):
                try:
                    with Image.open(p, formats=["PNG"]) as im:
                        im.load()
                        if im.size[0] <= 0 or im.size[1] <= 0:
                            raise SystemExit(f"ERROR: invalid frame dimensions at {p.name}: {im.size}")
                        if expected_size is None:
                            expected_size = im.size
                        elif im.size != expected_size:
                            raise SystemExit(f"ERROR: frame size mismatch at {p.name}: {im.size} != {expected_size}")
                        art = fit_object_cover(im, WIN_W, WIN_H, bg=palette.bg)
                except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
                    raise SystemExit(f"ERROR: failed to read frame {p.name}: {exc}") from None

                win_rgb = Image.composite(art, bg_solid, fade_mask)
                win_rgba = Image.alpha_composite(win_rgb.convert("RGBA"), ui_overlay)
                apply_frosted_pill(win_rgba, win_rgb, pill_rect, pill_mask, pill_surface)

                # Adaptive top-left sidebar toggle contrast based on local artwork luminance
                avg_rgb = win_rgb.crop(sb_box).resize((1, 1), RESAMPLE_BOX).getpixel((0, 0))
                sb_sprite = sidebar_icon_light if rel_lum(avg_rgb) < 0.36 else sidebar_icon_dark
                win_rgba.alpha_composite(sb_sprite, (sb_box[0], sb_box[1]))

                canvas = stage.copy()
                canvas.paste(win_rgba, (WIN_X, WIN_Y), win_mask)
                try:
                    canvas.convert("RGB").save(tmp_dir / f"frame_{idx:04d}.png", compress_level=1)
                except OSError as exc:
                    raise SystemExit(f"ERROR: failed to write intermediate frame {idx}: {exc}") from None

            pal = tmp_dir / "palette.png"
            try:
                subprocess.run(
                    [
                        ffmpeg_bin,
                        "-y",
                        "-v",
                        "error",
                        "-framerate",
                        str(args.fps),
                        "-i",
                        str(tmp_dir / "frame_%04d.png"),
                        "-vf",
                        f"palettegen=max_colors={args.colors}:stats_mode=full",
                        str(pal),
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                subprocess.run(
                    [
                        ffmpeg_bin,
                        "-y",
                        "-v",
                        "error",
                        "-framerate",
                        str(args.fps),
                        "-i",
                        str(tmp_dir / "frame_%04d.png"),
                        "-i",
                        str(pal),
                        "-lavfi",
                        "paletteuse=dither=bayer:bayer_scale=4",
                        "-loop",
                        "0",
                        str(tmp_gif),
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )
            except subprocess.CalledProcessError as exc:
                detail = (exc.stderr or exc.stdout or "").strip()
                suffix = f": {detail}" if detail else ""
                raise SystemExit(f"ERROR: ffmpeg failed (exit {exc.returncode}){suffix}") from None
            except OSError as exc:
                raise SystemExit(f"ERROR: failed to run ffmpeg: {exc}") from None

        try:
            sz = tmp_gif.stat().st_size
            if sz > int(args.max_mb * 1024 * 1024):
                print(f"ERROR: GIF is {sz / (1024 * 1024):.2f} MiB, exceeding --max-mb={args.max_mb}", file=sys.stderr)
                return 1
            os.replace(tmp_gif, args.out)
        except OSError as exc:
            raise SystemExit(f"ERROR: failed to finalize output {args.out}: {exc}") from None
    finally:
        if tmp_gif.exists():
            try:
                tmp_gif.unlink()
            except OSError:
                pass

    print(f"Wrote {args.out} ({sz / (1024 * 1024):.2f} MiB, {len(paths)} frames @ {args.fps} fps)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
