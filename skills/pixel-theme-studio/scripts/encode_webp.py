#!/usr/bin/env python3
"""Encode numbered frame_<digits>.png files into a looping animated WebP (<= 4 MiB) via Pillow."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

from PIL import Image, UnidentifiedImageError

sys.path.insert(0, str(Path(__file__).parent))
from _theme_utils import list_numbered_frames

MAX_BYTES = 4 * 1024 * 1024
ALPHA_MODES = {"RGBA", "LA", "PA", "RGBa", "La"}


def cumulative_durations_ms(count: int, fps: int) -> list[int]:
    """Distribute exact integer millisecond durations so total duration matches count / fps."""
    durations: list[int] = []
    prev = 0
    for i in range(1, count + 1):
        cur = round((i * 1000.0) / fps)
        durations.append(max(1, cur - prev))
        prev = cur
    return durations


def to_opaque_rgb(im: Image.Image) -> Image.Image:
    """Convert an image to opaque RGB, compositing any alpha/transparency over black (0, 0, 0)."""
    has_alpha = im.mode in ALPHA_MODES or "A" in im.getbands() or "transparency" in im.info
    if has_alpha:
        rgba = im.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
        return Image.alpha_composite(bg, rgba).convert("RGB")
    return im.convert("RGB")


def main() -> int:
    ap = argparse.ArgumentParser(description="Encode frame_<digits>.png to looping animated WebP via Pillow.")
    ap.add_argument("--frames-dir", required=True, type=Path, help="Directory of frame_<digits>.png files")
    ap.add_argument("--out", required=True, type=Path, help="Output .webp path")
    ap.add_argument("--fps", type=int, default=12, help="Frames per second 1-1000 (default: 12)")
    ap.add_argument("--quality", type=int, default=75, help="WebP quality 1-100 (default: 75)")
    ap.add_argument("--method", type=int, default=4, help="WebP compression method 0-6 (default: 4)")
    args = ap.parse_args()

    if not (1 <= args.fps <= 1000):
        print("ERROR: --fps must be in 1..1000", file=sys.stderr)
        return 1
    if not (1 <= args.quality <= 100):
        print("ERROR: --quality must be in 1..100", file=sys.stderr)
        return 1
    if not (0 <= args.method <= 6):
        print("ERROR: --method must be in 0..6", file=sys.stderr)
        return 1

    frames_dir = args.frames_dir.expanduser()
    out_path = args.out.expanduser()
    if out_path.exists() and out_path.is_dir():
        print(f"ERROR: --out is an existing directory: {out_path}", file=sys.stderr)
        return 1

    try:
        paths = list_numbered_frames(frames_dir)
    except (ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if len(paths) == 1:
        print(
            "WARNING: only 1 frame provided; Antigravity animated Home wallpapers require >= 2 frames",
            file=sys.stderr,
        )

    frames: list[Image.Image] = []
    expected_size: tuple[int, int] | None = None
    for p in paths:
        try:
            with Image.open(p, formats=["PNG"]) as im:
                if expected_size is None:
                    expected_size = im.size
                elif im.size != expected_size:
                    print(
                        f"ERROR: frame size mismatch at {p.name}: {im.size} != {expected_size}",
                        file=sys.stderr,
                    )
                    return 1
                frames.append(to_opaque_rgb(im))
        except (OSError, UnidentifiedImageError, Image.DecompressionBombError, ValueError) as exc:
            print(f"ERROR: failed to read frame {p.name}: {exc}", file=sys.stderr)
            return 1

    durations = cumulative_durations_ms(len(frames), args.fps)

    # Write atomically to a sibling temp file and validate size before replacing destination
    tmp_path: Path | None = None
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".tmp_webp_", suffix=".webp", dir=out_path.parent)
        os.close(fd)
        tmp_path = Path(tmp_name)
        frames[0].save(
            tmp_path,
            format="WEBP",
            save_all=True,
            append_images=frames[1:],
            duration=durations,
            loop=0,
            quality=args.quality,
            method=args.method,
        )
        sz = tmp_path.stat().st_size
        if sz > MAX_BYTES:
            print(
                f"ERROR: encoded WebP is {sz / (1024 * 1024):.2f} MiB, exceeding Antigravity's 4 MiB limit",
                file=sys.stderr,
            )
            return 1
        os.replace(tmp_path, out_path)
    except (OSError, ValueError) as exc:
        print(f"ERROR: failed to write WebP to {out_path}: {exc}", file=sys.stderr)
        return 1
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    print(
        f"Wrote {out_path} ({sz / (1024 * 1024):.2f} MiB, "
        f"{len(frames)} frames @ {args.fps} fps = {sum(durations) / 1000:.3f}s)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
