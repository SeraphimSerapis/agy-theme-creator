"""Offline unit, CLI, and seeded fuzz tests for pixel-theme-studio scripts."""

from __future__ import annotations

import contextlib
import io
import json
import math
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "skills" / "pixel-theme-studio" / "scripts"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import _theme_utils  # noqa: E402
import encode_webp  # noqa: E402
import frame_showcase_gif  # noqa: E402
import validate_theme  # noqa: E402


def _run_cli(script_name: str, args: list[str]) -> subprocess.CompletedProcess[str]:
    """Run one of the bundled CLI scripts in a clean subprocess."""
    cmd = [sys.executable, str(SCRIPTS_DIR / script_name), *args]
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def _save_solid_png(path: Path, size: tuple[int, int], color: tuple[int, ...], mode: str = "RGB") -> None:
    Image.new(mode, size, color).save(path, format="PNG")


def _make_animated_webp(path: Path, frames: int = 2, size: tuple[int, int] = (16, 16)) -> None:
    imgs = [Image.new("RGB", size, (10 + i * 40, 20 + i * 30, 60)) for i in range(frames)]
    imgs[0].save(
        path,
        format="WEBP",
        save_all=True,
        append_images=imgs[1:],
        duration=[100] * frames,
        loop=0,
        quality=75,
    )


def _make_static_webp(path: Path, size: tuple[int, int] = (16, 16)) -> None:
    Image.new("RGB", size, (25, 35, 55)).save(path, format="WEBP", quality=75)


def _valid_dark_theme(
    *,
    theme_id: str = "midnight-pixel",
    label: str = "Midnight Pixel",
    home_src: str = "wallpapers/home.webp",
    chat_src: str | None = "wallpapers/chat.svg",
) -> dict[str, object]:
    wallpapers: dict[str, object] = {
        "home": {"src": home_src, "opacity": 1, "rendering": "pixelated"},
    }
    if chat_src is not None:
        wallpapers["chat"] = {"src": chat_src, "opacity": 0.35, "rendering": "auto"}
    return {
        "id": theme_id,
        "label": label,
        "mode": "dark",
        "seeds": {
            "background": "#0f111a",
            "foreground": "#eef2f7",
            "primary": "#1d4ed8",
            "primaryForeground": "#ffffff",
            "codeForeground": "#cbd5e1",
            "card": "#181d2ae6",
            "border": "#334155aa",
            "cardBorder": "#475569cc",
            "homeGlow": "#3b82f688",
            "link": "#7dd3fc",
            "success": "#4ade80",
            "warning": "#fbbf24",
            "error": "#f87171",
        },
        "syntax": {
            "comment": "#94a3b8",
            "keyword": "#c084fc",
            "string": "#86efacff",
        },
        "wallpapers": wallpapers,
    }


def _valid_light_theme(
    *,
    theme_id: str = "daylight-pixel",
    label: str = "Daylight Pixel",
    home_src: str = "wallpapers/home.webp",
    chat_src: str | None = "wallpapers/chat.svg",
) -> dict[str, object]:
    wallpapers: dict[str, object] = {
        "home": {"src": home_src, "opacity": 1, "rendering": "pixelated"},
    }
    if chat_src is not None:
        wallpapers["chat"] = {"src": chat_src, "opacity": 0.4, "rendering": "auto"}
    return {
        "id": theme_id,
        "label": label,
        "mode": "light",
        "seeds": {
            "background": "#f6f4f0",
            "foreground": "#1c202c",
            "primary": "#1d4ed8",
            "primaryForeground": "#ffffff",
            "codeForeground": "#334155",
            "card": "#ffffffec",
            "border": "#cbd5e1",
            "cardBorder": "#94a3b888",
            "homeGlow": "#60a5fa66",
            "link": "#1d4ed8",
            "success": "#15803d",
            "warning": "#b45309",
            "error": "#b91c1c",
        },
        "syntax": {
            "comment": "#52525b",
            "keyword": "#6d28d9",
            "string": "#15803d",
        },
        "wallpapers": wallpapers,
    }


VALID_STATIC_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><rect width="16" height="16" fill="#0f111a"/></svg>'
)

ANIMATED_CSS_SVG_NO_REDUCED_MOTION = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
    "<style>@keyframes pulse { from { opacity: 0.5; } to { opacity: 1; } } "
    "rect { animation: pulse 4s infinite; }</style>"
    '<rect width="16" height="16" fill="#0f111a"/>'
    "</svg>"
)

ANIMATED_CSS_SVG_WITH_REDUCED_MOTION = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
    "<style>@keyframes pulse { from { opacity: 0.5; } to { opacity: 1; } } "
    "rect { animation: pulse 4s infinite; } "
    "@media (prefers-reduced-motion: reduce) { rect { animation: none; } }</style>"
    '<rect width="16" height="16" fill="#0f111a"/>'
    "</svg>"
)

ANIMATED_SMIL_SVG_NO_REDUCED_MOTION = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
    '<rect width="16" height="16" fill="#0f111a">'
    '<animate attributeName="opacity" values="0.6;1;0.6" dur="4s" repeatCount="indefinite"/>'
    "</rect>"
    "</svg>"
)

ANIMATED_SMIL_SVG_WITH_REDUCED_MOTION = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
    "<style>@media (prefers-reduced-motion: reduce) { rect { display: none; } }</style>"
    '<rect width="16" height="16" fill="#0f111a">'
    '<animate attributeName="opacity" values="0.6;1;0.6" dur="4s" repeatCount="indefinite"/>'
    "</rect>"
    "</svg>"
)


def _create_plugin(
    root: Path,
    *,
    name: str = "sample-plugin",
    themes: dict[str, dict[str, object] | str] | None = None,
    with_home_webp: bool = True,
    with_chat_svg: str | None = VALID_STATIC_SVG,
) -> Path:
    """Write a minimal plugin directory structure under root."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "plugin.json").write_text(json.dumps({"name": name, "version": "1.0.0"}), encoding="utf-8")
    themes_dir = root / "themes"
    themes_dir.mkdir(exist_ok=True)
    wp_dir = root / "wallpapers"
    wp_dir.mkdir(exist_ok=True)

    if with_home_webp:
        _make_animated_webp(wp_dir / "home.webp")
    if with_chat_svg is not None:
        (wp_dir / "chat.svg").write_text(with_chat_svg, encoding="utf-8")

    theme_map = themes if themes is not None else {"midnight.json": _valid_dark_theme()}
    for fname, content in theme_map.items():
        target = themes_dir / fname
        if isinstance(content, str):
            target.write_text(content, encoding="utf-8")
        else:
            target.write_text(json.dumps(content, indent=2), encoding="utf-8")
    return root


def _validate_in_process(
    plugin_dir: Path,
    *,
    require_animated_home: bool = False,
) -> tuple[bool, validate_theme.ValidationStats, str]:
    buf = io.StringIO()
    stats = validate_theme.ValidationStats()
    with contextlib.redirect_stdout(buf):
        ok = validate_theme.validate_plugin(
            plugin_dir,
            require_animated_home=require_animated_home,
            stats=stats,
        )
    return ok, stats, buf.getvalue()


class TestThemeUtils(unittest.TestCase):
    """Unit tests for _theme_utils.py."""

    def test_strip_jsonc_comments_trailing_commas_and_strings(self) -> None:
        raw = """// Leading comment with /* not a block start
{
  /* Multiline
     block comment with // inside */
  "url": "https://example.com/*keep*/?a=1,2", // inline comment
  "escaped": "quote \\" // still string \\" /* keep */",
  "slash_end": "a\\\\",
  "empty_list": ["",],
  "nums": [1, 2, /* mid */ 3, ],
  "nested": {
    "a": true,
  },/**/
}
// EOF comment without trailing newline"""
        parsed = json.loads(_theme_utils.strip_jsonc(raw))
        self.assertEqual(
            parsed,
            {
                "url": "https://example.com/*keep*/?a=1,2",
                "escaped": 'quote " // still string " /* keep */',
                "slash_end": "a\\",
                "empty_list": [""],
                "nums": [1, 2, 3],
                "nested": {"a": True},
            },
        )

    def test_load_jsonc_utf8_bom_and_comments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bom_theme.json"
            payload = '// BOM test\n{\n  "id": "bom-ok",\n  "list": [1, 2,],\n}\n'
            p.write_bytes(b"\xef\xbb\xbf" + payload.encode("utf-8"))
            self.assertEqual(_theme_utils.load_jsonc(p), {"id": "bom-ok", "list": [1, 2]})

    def test_unterminated_block_comment_reports_1_based_line_col(self) -> None:
        raw = '{\n  "a": 1,\n    /* unterminated comment\n  "b": 2\n}'
        with self.assertRaises(ValueError) as strip_ctx:
            _theme_utils.strip_jsonc(raw)
        self.assertIn("3:5:", str(strip_ctx.exception))
        self.assertIn("Unterminated block comment", str(strip_ctx.exception))

        # Edge case: "/*/" is not closed
        with self.assertRaises(ValueError) as slash_ctx:
            _theme_utils.strip_jsonc("/*/")
        self.assertIn("1:1:", str(slash_ctx.exception))

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "broken_comment.json"
            p.write_text(raw, encoding="utf-8")
            with self.assertRaises(ValueError) as load_ctx:
                _theme_utils.load_jsonc(p)
            msg = str(load_ctx.exception)
            lines = msg.splitlines()
            self.assertTrue(lines[0].startswith("broken_comment.json:3:5:"))
            self.assertEqual(lines[1], "      /* unterminated comment")
            self.assertEqual(lines[2], "      ^")

    def test_invalid_double_and_leading_commas_still_fail(self) -> None:
        bad_cases = ["[1,,]", "[1, , ]", "{,}", "[,]", '{"a": 1,,}', '{"a":,}', "[,,]"]
        for sample in bad_cases:
            with self.subTest(sample=sample):
                stripped = _theme_utils.strip_jsonc(sample)
                with self.assertRaises(json.JSONDecodeError):
                    json.loads(stripped)

    def test_load_jsonc_deep_nesting_converts_recursion_error(self) -> None:
        # Exceeds both Python 3.10-3.11 (~1000) and Python 3.12+/3.13+ C recursion limits
        depth = 12000
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "deep.json"
            p.write_text("[" * depth + "]" * depth, encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                _theme_utils.load_jsonc(p)
            self.assertIn("deep.json", str(ctx.exception))
            self.assertIn("nesting depth exceeded", str(ctx.exception))

    def test_load_jsonc_error_format_preserves_line_col_and_snippet_caret(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # Multiline comment before syntax error should keep exact 1-based line and column
            p = Path(tmp) / "syntax_err.json"
            p.write_text(
                '{\n  /* line 2\n     line 3 */\n  "ok": 1,\n  "bad": @\n}\n',
                encoding="utf-8",
            )
            with self.assertRaises(ValueError) as ctx:
                _theme_utils.load_jsonc(p)
            lines = str(ctx.exception).splitlines()
            self.assertEqual(len(lines), 3)
            self.assertTrue(lines[0].startswith("syntax_err.json:5:10:"))
            self.assertEqual(lines[1], '    "bad": @')
            self.assertEqual(lines[2], "           ^")

            # Long line (> 100 chars) should produce windowed snippet with ellipsis and aligned caret
            p_long = Path(tmp) / "long_err.json"
            prefix = '{"' + ("x" * 120) + '": '
            p_long.write_text(prefix + "@}\n", encoding="utf-8")
            with self.assertRaises(ValueError) as long_ctx:
                _theme_utils.load_jsonc(p_long)
            long_lines = str(long_ctx.exception).splitlines()
            self.assertEqual(len(long_lines), 3)
            self.assertTrue(long_lines[0].startswith(f"long_err.json:1:{len(prefix) + 1}:"))
            self.assertIn("...", long_lines[1])
            caret_col = long_lines[2].index("^")
            self.assertEqual(long_lines[1][caret_col], "@")

            # Tabs on error line should preserve 1-to-1 column caret alignment
            p_tab = Path(tmp) / "tab_err.json"
            p_tab.write_text('{\n\t"bad": @\n}\n', encoding="utf-8")
            with self.assertRaises(ValueError) as tab_ctx:
                _theme_utils.load_jsonc(p_tab)
            tab_lines = str(tab_ctx.exception).splitlines()
            self.assertEqual(len(tab_lines), 3)
            self.assertTrue(tab_lines[0].startswith("tab_err.json:2:9:"))
            self.assertEqual(tab_lines[1][tab_lines[2].index("^")], "@")

            # Empty and comment-only files raise clean ValueError with filename
            p_empty = Path(tmp) / "empty.json"
            p_empty.write_text("// only a comment\n", encoding="utf-8")
            with self.assertRaises(ValueError) as empty_ctx:
                _theme_utils.load_jsonc(p_empty)
            self.assertTrue(str(empty_ctx.exception).startswith("empty.json:"))

    def test_parse_hex_color_valid_and_invalid(self) -> None:
        self.assertEqual(_theme_utils.parse_hex_color("#0f8", allow_alpha=False), (0, 255, 136, 255))
        self.assertEqual(_theme_utils.parse_hex_color("#ABC", allow_alpha=True), (170, 187, 204, 255))
        self.assertEqual(_theme_utils.parse_hex_color("#1a2b3c", allow_alpha=False), (26, 43, 60, 255))
        self.assertEqual(_theme_utils.parse_hex_color("  #0f8 \t\n ", allow_alpha=False), (0, 255, 136, 255))

        # 8-digit #rrggbbaa
        self.assertIsNone(_theme_utils.parse_hex_color("#11223380", allow_alpha=False))
        self.assertIsNone(_theme_utils.parse_hex_color("#112233ff", allow_alpha=False))
        self.assertEqual(_theme_utils.parse_hex_color("#11223380", allow_alpha=True), (17, 34, 51, 128))
        self.assertEqual(_theme_utils.parse_hex_color("  #00000000 ", allow_alpha=True), (0, 0, 0, 0))

        # Invalid inputs
        invalid_values: list[object] = [
            None,
            123,
            True,
            ["#ffffff"],
            {"color": "#ffffff"},
            "",
            "   ",
            "ffffff",
            "#",
            "#12",
            "#ffff",  # 4-digit #rgba not allowed
            "#12345",
            "#1234567",
            "#123456789",
            "#gggggg",
            "#12345z",
            "#fff\n#000",
        ]
        for val in invalid_values:
            with self.subTest(val=val):
                self.assertIsNone(_theme_utils.parse_hex_color(val, allow_alpha=False))
                self.assertIsNone(_theme_utils.parse_hex_color(val, allow_alpha=True))

    def test_composite_over(self) -> None:
        self.assertEqual(_theme_utils.composite_over((200, 100, 50, 255), (10, 20, 30)), (200, 100, 50))
        self.assertEqual(_theme_utils.composite_over((200, 100, 50, 0), (10, 20, 30)), (10, 20, 30))
        self.assertEqual(_theme_utils.composite_over((255, 255, 255, 128), (0, 0, 0)), (128, 128, 128))
        self.assertEqual(_theme_utils.composite_over((200, 100, 50, 128), (20, 40, 60)), (110, 70, 55))

    def test_list_numbered_frames_ordering_and_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # Numeric ordering (frame_2.png before frame_10.png), ignoring non-matching files & subdirs
            d_num = root / "numeric"
            d_num.mkdir()
            for idx in (10, 2, 0, 11, 1, 3, 4, 5, 6, 7, 8, 9):
                (d_num / f"frame_{idx}.png").write_bytes(b"")
            (d_num / "notes.txt").write_text("ignore", encoding="utf-8")
            (d_num / "frame_99.png").mkdir()  # directory with matching name must be ignored
            ordered = _theme_utils.list_numbered_frames(d_num)
            self.assertEqual([p.name for p in ordered], [f"frame_{i}.png" for i in range(12)])
            self.assertLess(
                [p.name for p in ordered].index("frame_2.png"),
                [p.name for p in ordered].index("frame_10.png"),
            )

            # Non-zero start index
            d_nonzero = root / "nonzero"
            d_nonzero.mkdir()
            for idx in (5, 6, 7):
                (d_nonzero / f"frame_{idx}.png").write_bytes(b"")
            self.assertEqual(
                [p.name for p in _theme_utils.list_numbered_frames(d_nonzero)],
                ["frame_5.png", "frame_6.png", "frame_7.png"],
            )

            # Duplicate numeric index (frame_0.png + frame_0000.png)
            d_dup = root / "dup"
            d_dup.mkdir()
            (d_dup / "frame_0.png").write_bytes(b"")
            (d_dup / "frame_0000.png").write_bytes(b"")
            with self.assertRaisesRegex(ValueError, "Duplicate frame indices"):
                _theme_utils.list_numbered_frames(d_dup)

            # Non-contiguous gap
            d_gap = root / "gap"
            d_gap.mkdir()
            (d_gap / "frame_0.png").write_bytes(b"")
            (d_gap / "frame_2.png").write_bytes(b"")
            with self.assertRaisesRegex(ValueError, "Non-contiguous frame indices"):
                _theme_utils.list_numbered_frames(d_gap)

            # Missing directory
            with self.assertRaisesRegex(ValueError, "does not exist"):
                _theme_utils.list_numbered_frames(root / "does_not_exist")

            # File instead of directory
            not_dir = root / "plain_file.png"
            not_dir.write_bytes(b"x")
            with self.assertRaisesRegex(ValueError, "not a directory"):
                _theme_utils.list_numbered_frames(not_dir)

            # Empty directory
            d_empty = root / "empty"
            d_empty.mkdir()
            with self.assertRaisesRegex(ValueError, "No frame_<digits>.png"):
                _theme_utils.list_numbered_frames(d_empty)


class TestEncodeWebp(unittest.TestCase):
    """Unit and end-to-end CLI tests for encode_webp.py."""

    def test_cumulative_durations_ms_common_combos(self) -> None:
        cases = [
            (96, 12, 8000),
            (144, 16, 9000),
            (24, 24, 1000),
            (1, 12, 83),
            (10, 1000, 10),
        ]
        for count, fps, expected_total in cases:
            with self.subTest(count=count, fps=fps):
                durs = encode_webp.cumulative_durations_ms(count, fps)
                self.assertEqual(len(durs), count)
                self.assertTrue(all(d >= 1 for d in durs))
                self.assertEqual(sum(durs), expected_total)

    def test_to_opaque_rgb_composites_alpha_modes_over_black(self) -> None:
        # RGBA with hidden red under fully transparent pixels
        rgba = Image.new("RGBA", (4, 4), (255, 0, 0, 0))
        rgba.putpixel((3, 3), (0, 220, 100, 255))
        out_rgba = encode_webp.to_opaque_rgb(rgba)
        self.assertEqual(out_rgba.mode, "RGB")
        self.assertEqual(out_rgba.getpixel((0, 0)), (0, 0, 0))
        self.assertEqual(out_rgba.getpixel((3, 3)), (0, 220, 100))

        # LA with hidden white under transparent pixels
        la = Image.new("LA", (4, 4), (255, 0))
        la.putpixel((3, 3), (120, 255))
        out_la = encode_webp.to_opaque_rgb(la)
        self.assertEqual(out_la.mode, "RGB")
        self.assertEqual(out_la.getpixel((0, 0)), (0, 0, 0))
        self.assertEqual(out_la.getpixel((3, 3)), (120, 120, 120))

        # Palette PNG with transparency index 0 having bright magenta RGB entry
        pal_img = Image.new("P", (4, 4), 0)
        palette = [255, 0, 255, 0, 200, 255] + [0] * (256 * 3 - 6)
        pal_img.putpalette(palette)
        pal_img.info["transparency"] = 0
        pal_img.putpixel((3, 3), 1)
        out_p = encode_webp.to_opaque_rgb(pal_img)
        self.assertEqual(out_p.mode, "RGB")
        self.assertEqual(out_p.getpixel((0, 0)), (0, 0, 0))
        self.assertEqual(out_p.getpixel((3, 3)), (0, 200, 255))

    def test_cli_animated_webp_and_transparent_compositing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            frames_dir = root / "frames"
            frames_dir.mkdir()

            # Frame 0: RGBA transparent bright red on left, opaque blue on right
            f0 = Image.new("RGBA", (32, 32), (255, 0, 0, 0))
            ImageDraw.Draw(f0).rectangle([16, 0, 31, 31], fill=(20, 80, 220, 255))
            f0.save(frames_dir / "frame_0.png", format="PNG")

            # Frame 1: LA transparent bright white on left, opaque gray on right
            f1 = Image.new("LA", (32, 32), (255, 0))
            ImageDraw.Draw(f1).rectangle([16, 0, 31, 31], fill=(160, 255))
            f1.save(frames_dir / "frame_1.png", format="PNG")

            # Frame 2: Palette image with transparent magenta index 0 on left, cyan index 1 on right
            f2 = Image.new("P", (32, 32), 0)
            palette = [255, 0, 255, 0, 200, 240] + [0] * (256 * 3 - 6)
            f2.putpalette(palette)
            ImageDraw.Draw(f2).rectangle([16, 0, 31, 31], fill=1)
            f2.save(frames_dir / "frame_2.png", format="PNG", transparency=0)

            # Frame 3: Opaque RGB frame
            f3 = Image.new("RGB", (32, 32), (0, 0, 0))
            ImageDraw.Draw(f3).rectangle([16, 0, 31, 31], fill=(40, 200, 80))
            f3.save(frames_dir / "frame_3.png", format="PNG")

            out_webp = root / "out" / "home.webp"
            res = _run_cli(
                "encode_webp.py",
                ["--frames-dir", str(frames_dir), "--out", str(out_webp), "--fps", "12", "--quality", "95"],
            )
            self.assertEqual(res.returncode, 0, msg=res.stderr)
            self.assertNotIn("Traceback", res.stderr)
            self.assertTrue(out_webp.is_file())
            self.assertLessEqual(out_webp.stat().st_size, encode_webp.MAX_BYTES)

            with Image.open(out_webp) as im:
                self.assertTrue(getattr(im, "is_animated", False))
                self.assertEqual(getattr(im, "n_frames", 1), 4)
                for idx in range(4):
                    im.seek(idx)
                    px = im.convert("RGB").getpixel((4, 16))
                    # Left half was fully transparent (with red/white/magenta underlying RGB);
                    # compositing over black must keep it dark with zero bright RGB bleed.
                    self.assertTrue(
                        all(ch < 25 for ch in px),
                        msg=f"Frame {idx} leaked transparent RGB: {px}",
                    )

    def test_cli_single_frame_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            frames_dir = root / "frames"
            frames_dir.mkdir()
            _save_solid_png(frames_dir / "frame_0.png", (16, 16), (10, 20, 30))
            out_webp = root / "single.webp"
            res = _run_cli("encode_webp.py", ["--frames-dir", str(frames_dir), "--out", str(out_webp)])
            self.assertEqual(res.returncode, 0, msg=res.stderr)
            self.assertIn("WARNING:", res.stderr)
            self.assertNotIn("Traceback", res.stderr)
            self.assertTrue(out_webp.is_file())

    def test_cli_error_paths_clean_without_tracebacks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            valid_frames = root / "valid_frames"
            valid_frames.mkdir()
            _save_solid_png(valid_frames / "frame_0.png", (16, 16), (10, 20, 30))
            _save_solid_png(valid_frames / "frame_1.png", (16, 16), (20, 30, 40))

            mismatch_frames = root / "mismatch"
            mismatch_frames.mkdir()
            _save_solid_png(mismatch_frames / "frame_0.png", (16, 16), (10, 20, 30))
            _save_solid_png(mismatch_frames / "frame_1.png", (32, 16), (20, 30, 40))

            corrupt_frames = root / "corrupt"
            corrupt_frames.mkdir()
            (corrupt_frames / "frame_0.png").write_bytes(b"not a valid png file")

            existing_dir = root / "existing_dir"
            existing_dir.mkdir()

            out_file = root / "out.webp"
            bad_invocations = [
                ("fps=0", ["--frames-dir", str(valid_frames), "--out", str(out_file), "--fps", "0"]),
                ("fps=1001", ["--frames-dir", str(valid_frames), "--out", str(out_file), "--fps", "1001"]),
                ("quality=0", ["--frames-dir", str(valid_frames), "--out", str(out_file), "--quality", "0"]),
                ("quality=101", ["--frames-dir", str(valid_frames), "--out", str(out_file), "--quality", "101"]),
                ("method=-1", ["--frames-dir", str(valid_frames), "--out", str(out_file), "--method", "-1"]),
                ("method=7", ["--frames-dir", str(valid_frames), "--out", str(out_file), "--method", "7"]),
                ("out is dir", ["--frames-dir", str(valid_frames), "--out", str(existing_dir)]),
                ("missing frames dir", ["--frames-dir", str(root / "missing"), "--out", str(out_file)]),
                ("size mismatch", ["--frames-dir", str(mismatch_frames), "--out", str(out_file)]),
                ("corrupt png", ["--frames-dir", str(corrupt_frames), "--out", str(out_file)]),
            ]
            for label, cli_args in bad_invocations:
                with self.subTest(case=label):
                    res = _run_cli("encode_webp.py", cli_args)
                    self.assertEqual(res.returncode, 1)
                    self.assertIn("ERROR:", res.stderr)
                    self.assertNotIn("Traceback", res.stderr)
                    self.assertNotIn("Traceback", res.stdout)

    def test_oversize_webp_fails_and_cleans_up_temp_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            frames_dir = root / "frames"
            frames_dir.mkdir()
            _save_solid_png(frames_dir / "frame_0.png", (32, 32), (10, 20, 30))
            _save_solid_png(frames_dir / "frame_1.png", (32, 32), (200, 150, 40))
            out_dir = root / "out"
            out_path = out_dir / "too_big.webp"

            orig_max = encode_webp.MAX_BYTES
            orig_argv = sys.argv
            self.addCleanup(setattr, encode_webp, "MAX_BYTES", orig_max)
            self.addCleanup(setattr, sys, "argv", orig_argv)
            encode_webp.MAX_BYTES = 10
            sys.argv = ["encode_webp.py", "--frames-dir", str(frames_dir), "--out", str(out_path)]

            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                rc = encode_webp.main()
            self.assertEqual(rc, 1)
            self.assertIn("ERROR: encoded WebP is", err_buf.getvalue())
            self.assertFalse(out_path.exists())
            self.assertEqual(list(out_dir.iterdir()), [])


class TestValidateTheme(unittest.TestCase):
    """Unit and CLI tests for validate_theme.py."""

    def test_cli_valid_dark_and_light_plugins_with_jsonc_bom_and_wallpapers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dark_dir = _create_plugin(
                root / "dark-plugin",
                name="dark-plugin",
                themes={},
                with_home_webp=True,
                with_chat_svg=ANIMATED_CSS_SVG_WITH_REDUCED_MOTION,
            )
            dark_jsonc = (
                "// Dark theme in JSONC with BOM and trailing commas\n"
                "{\n"
                '  "id": "midnight-jsonc",\n'
                '  "label": "Midnight JSONC",\n'
                '  "mode": "dark",\n'
                "  /* Core and extra seeds */\n"
                '  "seeds": {\n'
                '    "background": "#0f111a",\n'
                '    "foreground": "#eef",\n'
                '    "primary": "#1d4ed8",\n'
                '    "primaryForeground": "#fff",\n'
                '    "codeForeground": "#cbd5e1",\n'
                '    "card": "#181d2ae6",\n'
                '    "link": "#7dd3fc",\n'
                '    "success": "#4ade80",\n'
                '    "warning": "#fbbf24",\n'
                '    "error": "#f87171",\n'
                "  },\n"
                '  "syntax": { "comment": "#94a3b8", },\n'
                '  "wallpapers": {\n'
                '    "home": { "src": "wallpapers/home.webp", "opacity": 1, "rendering": "pixelated", },\n'
                '    "chat": { "src": "wallpapers/chat.svg", "opacity": 0.35, "rendering": "auto", },\n'
                "  },\n"
                "}\n"
            )
            (dark_dir / "themes" / "midnight.json").write_bytes(b"\xef\xbb\xbf" + dark_jsonc.encode("utf-8"))

            light_dir = _create_plugin(
                root / "light-plugin",
                name="light-plugin",
                themes={"daylight.json": _valid_light_theme()},
                with_home_webp=True,
                with_chat_svg=VALID_STATIC_SVG,
            )

            res = _run_cli("validate_theme.py", ["--require-animated-home", str(dark_dir), str(light_dir)])
            self.assertEqual(res.returncode, 0, msg=res.stdout + res.stderr)
            self.assertIn("ALL VALIDATIONS PASSED", res.stdout)
            self.assertIn("Summary: 2 theme(s) checked, 2 passed, 0 warning(s), 0 failure(s)", res.stdout)

    def test_reserved_builtin_labels_and_whitespace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = [
                ("both_in_dark", "dark", "Default", False),
                ("both_in_light", "light", "Catppuccin", False),
                ("dark_only_in_dark", "dark", "Tokyo Night", False),
                ("dark_only_in_light_allowed", "light", "Tokyo Night", True),
                ("light_only_in_light", "light", "One Light", False),
                ("light_only_in_dark_allowed", "dark", "One Light", True),
                ("trailing_whitespace_reserved", "dark", "Default ", False),
                ("surrounding_whitespace_reserved", "light", "  Default Light  ", False),
            ]
            for idx, (name, mode, label, should_pass) in enumerate(cases):
                with self.subTest(case=name):
                    theme = _valid_light_theme(label=label) if mode == "light" else _valid_dark_theme(label=label)
                    pdir = _create_plugin(root / f"p_{idx}", themes={"t.json": theme})
                    ok, _stats, out = _validate_in_process(pdir)
                    self.assertEqual(ok, should_pass, msg=out)
                    if not should_pass:
                        self.assertIn("reserved built-in", out)

    def test_contrast_checks_background_and_card_translucent_and_tokens(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 1) Passes on #000000 background, FAILS on translucent #ffffff80 card (-> #808080)
            t_card_fail = _valid_dark_theme()
            seeds = dict(t_card_fail["seeds"])  # type: ignore[arg-type]
            seeds["background"] = "#000000"
            seeds["card"] = "#ffffff80"
            seeds["foreground"] = "#d8d8d8"
            t_card_fail["seeds"] = seeds
            p1 = _create_plugin(root / "card_fail", themes={"t.json": t_card_fail})
            ok, _stats, out = _validate_in_process(p1)
            self.assertFalse(ok)
            self.assertIn("PASS foreground / background:", out)
            self.assertIn("FAIL foreground / card:", out)
            self.assertIn("#d8d8d8", out)
            self.assertIn("#ffffff80 -> #808080", out)
            self.assertIn("to reach >= 4.5:1", out)

            # 2) Fails primaryForeground / primary, secondary tokens, and syntax.comment with hex + hint
            t_tokens_fail = _valid_dark_theme()
            t_tokens_fail["seeds"] = {
                "background": "#101218",
                "foreground": "#eef2f7",
                "card": "#181c24",
                "primary": "#2244aa",
                "primaryForeground": "#3355bb",  # fails >= 4.5:1 on primary
                "codeForeground": "#222630",  # fails >= 3.0:1 on bg & card
                "link": "#232833",
                "success": "#202b24",
                "warning": "#2c281e",
                "error": "#2e2022",
            }
            t_tokens_fail["syntax"] = {"comment": "#262b36"}
            p2 = _create_plugin(root / "tokens_fail", themes={"t.json": t_tokens_fail})
            ok2, _stats2, out2 = _validate_in_process(p2)
            self.assertFalse(ok2)
            for expected_check in (
                "FAIL primaryForeground / primary:",
                "FAIL codeForeground / background:",
                "FAIL codeForeground / card:",
                "FAIL link / background:",
                "FAIL link / card:",
                "FAIL success / background:",
                "FAIL success / card:",
                "FAIL warning / background:",
                "FAIL warning / card:",
                "FAIL error / background:",
                "FAIL error / card:",
                "FAIL syntax.comment / background:",
                "FAIL syntax.comment / card:",
            ):
                self.assertIn(expected_check, out2)
            self.assertIn("fg=#3355bb, surface=#2244aa", out2)
            self.assertIn("lighten foreground or darken surface to reach >= 3.0:1", out2)

            # 3) Foreground passes on opaque dark card but fails on lighter background; light-mode fix hint
            t_bg_fail = _valid_light_theme()
            t_bg_fail["seeds"] = {
                "background": "#f5f5f5",
                "card": "#ffffff",
                "foreground": "#c0c0c0",  # too light on both light surfaces
                "primary": "#1d4ed8",
                "primaryForeground": "#ffffff",
            }
            p3 = _create_plugin(root / "light_fail", themes={"t.json": t_bg_fail})
            ok3, _s3, out3 = _validate_in_process(p3)
            self.assertFalse(ok3)
            self.assertIn("FAIL foreground / background:", out3)
            self.assertIn("FAIL foreground / card:", out3)
            self.assertIn("darken foreground or lighten surface to reach >= 4.5:1", out3)

    def test_plugin_manifest_limits_core_seeds_and_fallback_reserved_label(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # Missing plugin.json
            p_no_manifest = root / "no_manifest"
            p_no_manifest.mkdir()
            ok, _s, out = _validate_in_process(p_no_manifest)
            self.assertFalse(ok)
            self.assertIn("FAIL missing", out)

            # Invalid manifest (empty name)
            p_bad_manifest = _create_plugin(root / "bad_manifest")
            (p_bad_manifest / "plugin.json").write_text('{"name": "   "}', encoding="utf-8")
            ok, _s, out = _validate_in_process(p_bad_manifest)
            self.assertFalse(ok)
            self.assertIn("non-empty string 'name'", out)

            # Non-object JSON root & > 64 KiB theme file
            p_root = _create_plugin(root / "bad_root", themes={"arr.json": "[1, 2, 3]"})
            ok, _s, out = _validate_in_process(p_root)
            self.assertFalse(ok)
            self.assertIn("root must be a JSON object", out)

            p_big = _create_plugin(root / "big_theme", themes={"big.json": " " * (validate_theme.MAX_THEME_BYTES + 10)})
            ok, _s, out = _validate_in_process(p_big)
            self.assertFalse(ok)
            self.assertIn("exceeds 64 KiB limit", out)

            # > 32 themes in one plugin
            many_themes = {
                f"t{i:02d}.json": _valid_dark_theme(theme_id=f"id-{i}", label=f"Theme {i}")
                for i in range(validate_theme.MAX_THEMES_PER_PLUGIN + 1)
            }
            p_many = _create_plugin(root / "many_themes", themes=many_themes)
            ok, _s, out = _validate_in_process(p_many)
            self.assertFalse(ok)
            self.assertIn(f"at most {validate_theme.MAX_THEMES_PER_PLUGIN} per plugin", out)

            # Core seeds reject #rrggbbaa, missing core seeds rejected, fallback stem "Default.json" rejected
            t_core_alpha = {
                "seeds": {
                    "background": "#0f111aff",
                    "foreground": "#eef2f7cc",
                    "primary": "#1d4ed8ff",
                    "primaryForeground": "#ffffffff",
                    "codeForeground": "#cbd5e1aa",
                }
            }
            p_core = _create_plugin(root / "core_alpha", themes={"Default.json": t_core_alpha})
            ok, _s, out = _validate_in_process(p_core)
            self.assertFalse(ok)
            self.assertIn("label 'Default' is a reserved built-in", out)
            for key in ("background", "foreground", "primary", "primaryForeground", "codeForeground"):
                self.assertIn(f"FAIL seeds.{key}=", out)

            p_missing_core = _create_plugin(root / "missing_core", themes={"t.json": {"id": "empty", "seeds": {}}})
            ok, _s, out = _validate_in_process(p_missing_core)
            self.assertFalse(ok)
            for key in ("background", "foreground", "primary"):
                self.assertIn(f"FAIL missing required core seed '{key}'", out)

    def test_duplicate_id_fails_and_duplicate_mode_label_warns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # Duplicate id -> FAIL
            p_dup_id = _create_plugin(
                root / "dup_id",
                themes={
                    "a.json": _valid_dark_theme(theme_id="same-id", label="Label A"),
                    "b.json": _valid_dark_theme(theme_id="same-id", label="Label B"),
                },
            )
            ok_id, stats_id, out_id = _validate_in_process(p_dup_id)
            self.assertFalse(ok_id)
            self.assertGreaterEqual(stats_id.failures, 1)
            self.assertIn("duplicate theme id 'same-id'", out_id)

            # Duplicate (mode, label) with unique ids -> WARN only, CLI exits 0
            p_dup_lbl = _create_plugin(
                root / "dup_label",
                themes={
                    "a.json": _valid_dark_theme(theme_id="id-a", label="Shared Label"),
                    "b.json": _valid_dark_theme(theme_id="id-b", label="Shared Label"),
                },
            )
            res = _run_cli("validate_theme.py", [str(p_dup_lbl)])
            self.assertEqual(res.returncode, 0, msg=res.stdout + res.stderr)
            self.assertIn("WARN duplicate (dark, 'Shared Label')", res.stdout)
            self.assertIn("1 warning(s), 0 failure(s)", res.stdout)
            self.assertIn("ALL VALIDATIONS PASSED", res.stdout)

    def test_explicit_mode_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            t_light_case = _valid_light_theme()
            t_light_case["mode"] = "Light"
            ok_l, _s, out_l = _validate_in_process(_create_plugin(root / "m_light", themes={"t.json": t_light_case}))
            self.assertTrue(ok_l, msg=out_l)

            for idx, bad_mode in enumerate(("drak", 123, True, None)):
                with self.subTest(mode=bad_mode):
                    t_bad = _valid_dark_theme()
                    t_bad["mode"] = bad_mode
                    ok_b, _sb, out_b = _validate_in_process(
                        _create_plugin(root / f"m_bad_{idx}", themes={"t.json": t_bad})
                    )
                    self.assertFalse(ok_b)
                    self.assertIn(f"FAIL mode={bad_mode!r}:", out_b)

    def test_unconditional_syntax_validation_without_valid_background(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for label, bg_update in (("missing_bg", None), ("invalid_bg", "#nothex")):
                with self.subTest(case=label):
                    theme = _valid_dark_theme()
                    seeds = dict(theme["seeds"])  # type: ignore[arg-type]
                    if bg_update is None:
                        seeds.pop("background")
                    else:
                        seeds["background"] = bg_update
                    theme["seeds"] = seeds
                    theme["syntax"] = {"comment": "#badcolor", "keyword": 42}
                    pdir = _create_plugin(root / label, themes={"t.json": theme})
                    ok, _stats, out = _validate_in_process(pdir)
                    self.assertFalse(ok)
                    self.assertIn("FAIL syntax.comment='#badcolor':", out)
                    self.assertIn("FAIL syntax.keyword=42:", out)

    def test_wallpaper_surfaces_opacity_rendering_svg_and_animated_home(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # Unknown surface -> WARN, exit 0
            t_unk = _valid_dark_theme()
            t_unk["wallpapers"] = {
                "home": {"src": "wallpapers/home.webp", "opacity": 1, "rendering": "pixelated"},
                "sidebar": {"src": "wallpapers/chat.svg", "opacity": 0.5},
            }
            ok, stats, out = _validate_in_process(_create_plugin(root / "unk_surf", themes={"t.json": t_unk}))
            self.assertTrue(ok, msg=out)
            self.assertEqual(stats.warnings, 1)
            self.assertIn("WARN wallpapers.sidebar: unknown surface", out)

            # Invalid opacities (including JSON NaN/Infinity, bool, 0, negative, >1, string, null) -> FAIL
            raw_opacities = [
                ("bool_true", "true"),
                ("bool_false", "false"),
                ("zero", "0"),
                ("negative", "-0.5"),
                ("gt_one", "1.5"),
                ("nan", "NaN"),
                ("pos_inf", "Infinity"),
                ("neg_inf", "-Infinity"),
                ("string", '"0.5"'),
                ("null", "null"),
            ]
            for name, raw_val in raw_opacities:
                with self.subTest(opacity=name):
                    base = json.dumps(_valid_dark_theme()).replace('"opacity": 1', f'"opacity": {raw_val}', 1)
                    pdir = _create_plugin(root / f"op_{name}", themes={"t.json": base})
                    ok_op, _st, out_op = _validate_in_process(pdir)
                    self.assertFalse(ok_op, msg=out_op)
                    self.assertIn("FAIL wallpapers.home: opacity=", out_op)

            # home.opacity != 1 under --require-animated-home -> WARN, still passes
            t_op_warn = _valid_dark_theme()
            t_op_warn["wallpapers"] = {
                "home": {"src": "wallpapers/home.webp", "opacity": 0.85, "rendering": "pixelated"},
            }
            ok_ow, stats_ow, out_ow = _validate_in_process(
                _create_plugin(root / "op_warn", themes={"t.json": t_op_warn}),
                require_animated_home=True,
            )
            self.assertTrue(ok_ow, msg=out_ow)
            self.assertEqual(stats_ow.warnings, 1)
            self.assertIn("WARN wallpapers.home: opacity=0.85", out_ow)

            # Invalid rendering -> FAIL
            t_ren = _valid_dark_theme()
            t_ren["wallpapers"] = {
                "home": {"src": "wallpapers/home.webp", "opacity": 1, "rendering": "smooth"},
            }
            ok_r, _sr, out_r = _validate_in_process(_create_plugin(root / "bad_render", themes={"t.json": t_ren}))
            self.assertFalse(ok_r)
            self.assertIn("FAIL wallpapers.home: rendering='smooth'", out_r)

            # SVG validation failures: DOCTYPE, bad UTF-8, invalid XML, wrong root tag
            svg_fail_cases: list[tuple[str, bytes, str]] = [
                (
                    "doctype",
                    (
                        b'<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://example.com/svg.dtd">'
                        b'<svg xmlns="http://www.w3.org/2000/svg"/>'
                    ),
                    "DOCTYPE/DTD",
                ),
                ("bad_utf8", b"\xff\xfe<svg/>", "UTF-8"),
                ("bad_xml", b'<svg xmlns="http://www.w3.org/2000/svg"><rect></svg>', "invalid SVG XML"),
                ("wrong_root", b'<html xmlns="http://www.w3.org/1999/xhtml"/>', "root element"),
                ("missing_xmlns", b"<svg/>", "root element"),
            ]
            for name, payload, expected_err in svg_fail_cases:
                with self.subTest(svg_case=name):
                    pdir = _create_plugin(root / f"svg_{name}", with_chat_svg=None)
                    (pdir / "wallpapers" / "chat.svg").write_bytes(payload)
                    ok_s, _ss, out_s = _validate_in_process(pdir)
                    self.assertFalse(ok_s, msg=out_s)
                    self.assertIn(expected_err, out_s)

            # Animated SVG reduced-motion warnings vs clean pass
            for name, svg_body, expect_warn in (
                ("css_no_rm", ANIMATED_CSS_SVG_NO_REDUCED_MOTION, True),
                ("smil_no_rm", ANIMATED_SMIL_SVG_NO_REDUCED_MOTION, True),
                ("css_with_rm", ANIMATED_CSS_SVG_WITH_REDUCED_MOTION, False),
                ("smil_with_rm", ANIMATED_SMIL_SVG_WITH_REDUCED_MOTION, False),
            ):
                with self.subTest(anim_svg=name):
                    pdir = _create_plugin(root / f"anim_{name}", with_chat_svg=svg_body)
                    ok_a, stats_a, out_a = _validate_in_process(pdir)
                    self.assertTrue(ok_a, msg=out_a)
                    if expect_warn:
                        self.assertEqual(stats_a.warnings, 1, msg=out_a)
                        self.assertIn("prefers-reduced-motion", out_a)
                    else:
                        self.assertEqual(stats_a.warnings, 0, msg=out_a)

            # --require-animated-home rejects static WebP, .svg on home, or non-pixelated rendering
            p_static = _create_plugin(root / "req_static", with_home_webp=False)
            _make_static_webp(p_static / "wallpapers" / "home.webp")
            ok_st, _sst, out_st = _validate_in_process(p_static, require_animated_home=True)
            self.assertFalse(ok_st)
            self.assertIn("expected animated .webp", out_st)

            t_svg_home = _valid_dark_theme(home_src="wallpapers/chat.svg", chat_src=None)
            p_svg_home = _create_plugin(root / "req_svg_home", themes={"t.json": t_svg_home}, with_home_webp=False)
            ok_sh, _ssh, out_sh = _validate_in_process(p_svg_home, require_animated_home=True)
            self.assertFalse(ok_sh)
            self.assertIn("got .svg", out_sh)

            t_auto_home = _valid_dark_theme()
            t_auto_home["wallpapers"] = {
                "home": {"src": "wallpapers/home.webp", "opacity": 1, "rendering": "auto"},
            }
            p_auto_home = _create_plugin(root / "req_auto_home", themes={"t.json": t_auto_home})
            ok_ah, _sah, out_ah = _validate_in_process(p_auto_home, require_animated_home=True)
            self.assertFalse(ok_ah)
            self.assertIn("expected rendering='pixelated'", out_ah)

            # Missing wallpapers.home under --require-animated-home
            t_no_home = _valid_dark_theme()
            t_no_home["wallpapers"] = {}
            ok_nh, _snh, out_nh = _validate_in_process(
                _create_plugin(root / "req_no_home", themes={"t.json": t_no_home}),
                require_animated_home=True,
            )
            self.assertFalse(ok_nh)
            self.assertIn("missing wallpapers.home", out_nh)

            # Absolute path, relative traversal, unsupported extension, oversize SVG, corrupt WebP
            outside_file = root / "outside_escape.webp"
            _make_animated_webp(outside_file)
            for case_name, src_val, expected_msg in (
                ("absolute_src", str(outside_file), "relative path inside the plugin"),
                ("traversal_src", "../outside_escape.webp", "escapes plugin root"),
                ("unsupported_ext", "wallpapers/home.bmp", "unsupported format '.bmp'"),
            ):
                with self.subTest(wallpaper_src=case_name):
                    pdir = _create_plugin(root / f"wp_{case_name}")
                    (pdir / "wallpapers" / "home.bmp").write_bytes(b"BM")
                    theme = _valid_dark_theme(home_src=src_val)
                    (pdir / "themes" / "midnight.json").write_text(json.dumps(theme), encoding="utf-8")
                    ok_w, _sw, out_w = _validate_in_process(pdir)
                    self.assertFalse(ok_w, msg=out_w)
                    self.assertIn(expected_msg, out_w)

            p_big_svg = _create_plugin(root / "big_svg", with_chat_svg=None)
            (p_big_svg / "wallpapers" / "chat.svg").write_bytes(
                b'<svg xmlns="http://www.w3.org/2000/svg">' + (b" " * (validate_theme.MAX_SVG_BYTES + 64)) + b"</svg>"
            )
            ok_bs, _sbs, out_bs = _validate_in_process(p_big_svg)
            self.assertFalse(ok_bs)
            self.assertIn("exceeds 512 KiB limit", out_bs)

            p_corrupt_webp = _create_plugin(root / "corrupt_webp", with_home_webp=False)
            (p_corrupt_webp / "wallpapers" / "home.webp").write_bytes(b"not a webp")
            ok_cw, _scw, out_cw = _validate_in_process(p_corrupt_webp)
            self.assertFalse(ok_cw)
            self.assertIn("unreadable or unsafe image", out_cw)

    def test_symlinks_and_decompression_bomb_safety(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside_theme = root / "outside_theme.json"
            outside_theme.write_text(json.dumps(_valid_dark_theme()), encoding="utf-8")
            outside_webp = root / "outside_home.webp"
            _make_animated_webp(outside_webp)

            # Broken symlink in themes/*.json
            p_broken = _create_plugin(root / "broken_link")
            (p_broken / "themes" / "broken.json").symlink_to(root / "nonexistent_target.json")
            ok_b, _sb, out_b = _validate_in_process(p_broken)
            self.assertFalse(ok_b)
            self.assertIn("cannot resolve theme file", out_b)

            # Escaping symlink in themes/*.json
            p_esc_theme = _create_plugin(root / "esc_theme", themes={})
            (p_esc_theme / "themes" / "escape.json").symlink_to(outside_theme)
            ok_et, _set, out_et = _validate_in_process(p_esc_theme)
            self.assertFalse(ok_et)
            self.assertIn("escapes plugin root", out_et)

            # Escaping symlink in wallpapers.home
            p_esc_wp = _create_plugin(root / "esc_wp", with_home_webp=False)
            (p_esc_wp / "wallpapers" / "home.webp").symlink_to(outside_webp)
            ok_ew, _sew, out_ew = _validate_in_process(p_esc_wp)
            self.assertFalse(ok_ew)
            self.assertIn("escapes plugin root", out_ew)

            # Embedded NUL byte in wallpapers.home.src fails cleanly instead of raising ValueError
            p_nul = _create_plugin(
                root / "nul_wp",
                themes={
                    "nul.json": {
                        **_valid_dark_theme(),
                        "wallpapers": {"home": {"src": "wallpapers/a\x00b.webp", "rendering": "pixelated"}},
                    }
                },
            )
            ok_nul, _snul, out_nul = _validate_in_process(p_nul)
            self.assertFalse(ok_nul)
            self.assertIn("missing or unreadable asset", out_nul)
            self.assertNotIn("Traceback", out_nul)

            # DecompressionBombError handled cleanly as FAIL without traceback
            p_bomb = _create_plugin(root / "bomb_plugin")
            orig_max_pixels = Image.MAX_IMAGE_PIXELS
            self.addCleanup(setattr, Image, "MAX_IMAGE_PIXELS", orig_max_pixels)
            # 16x16 = 256 pixels > 2 * 10 triggers Pillow's DecompressionBombError cleanly
            Image.MAX_IMAGE_PIXELS = 10
            ok_bomb, _sbomb, out_bomb = _validate_in_process(p_bomb)
            self.assertFalse(ok_bomb)
            self.assertIn("unreadable or unsafe image", out_bomb)
            self.assertNotIn("Traceback", out_bomb)

    def test_format_spoofing_rejected_by_decoder_allowlist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Save a real BMP payload under .webp and .png extensions; allowlist must reject it
            p_spoof = _create_plugin(root / "spoof_plugin", with_home_webp=False)
            Image.new("RGB", (8, 8), (12, 34, 56)).save(p_spoof / "wallpapers" / "home.webp", format="BMP")
            ok_sp, _ssp, out_sp = _validate_in_process(p_spoof)
            self.assertFalse(ok_sp)
            self.assertIn("unreadable or unsafe image", out_sp)

            frames_dir = root / "spoof_frames"
            frames_dir.mkdir()
            Image.new("RGB", (16, 9), (12, 34, 56)).save(frames_dir / "frame_0000.png", format="BMP")
            Image.new("RGB", (16, 9), (12, 34, 56)).save(frames_dir / "frame_0001.png", format="BMP")

            r_webp = _run_cli(
                "encode_webp.py",
                [
                    "--frames-dir",
                    str(frames_dir),
                    "--out",
                    str(root / "out.webp"),
                ],
            )
            self.assertNotEqual(r_webp.returncode, 0)
            self.assertIn("ERROR:", r_webp.stderr)
            self.assertNotIn("Traceback", r_webp.stderr)

            theme_path = root / "theme.json"
            theme_path.write_text(json.dumps(_valid_dark_theme()), encoding="utf-8")
            r_gif = _run_cli(
                "frame_showcase_gif.py",
                [
                    "--frames-dir",
                    str(frames_dir),
                    "--theme",
                    str(theme_path),
                    "--out",
                    str(root / "out.gif"),
                ],
            )
            self.assertNotEqual(r_gif.returncode, 0)
            self.assertIn("ERROR:", r_gif.stderr)
            self.assertNotIn("Traceback", r_gif.stderr)


class TestFrameShowcaseGif(unittest.TestCase):
    """Unit and end-to-end CLI tests for frame_showcase_gif.py."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.font_path = frame_showcase_gif.find_system_font()

    def test_resolve_theme_palette_tokens_mode_contrast_and_extreme_cards(self) -> None:
        # Honors mode, homeGlow, border, cardBorder
        dark_palette = frame_showcase_gif.resolve_theme_palette(
            {
                "mode": "dark",
                "seeds": {
                    "background": "#0f111a",
                    "foreground": "#eef2f7",
                    "primary": "#3b82f6",
                    "card": "#181d2a",
                    "homeGlow": "#ff00aa20",
                    "border": "#11223399",
                    "cardBorder": "#445566bb",
                },
            }
        )
        self.assertFalse(dark_palette.is_light)
        self.assertEqual(dark_palette.home_glow_rgb, (255, 0, 170))
        self.assertAlmostEqual(dark_palette.home_glow_alpha_scale, 0.45, places=4)
        self.assertEqual(dark_palette.window_border, (17, 34, 51, 153))
        self.assertEqual(dark_palette.card_border, (68, 85, 102, 187))
        self.assertEqual(dark_palette.pill_border, (68, 85, 102, 187))
        self.assertEqual(dark_palette.input_border, (68, 85, 102, 187))

        # Light-mode muted contrast >= 4.7:1 against BOTH card and recessed across realistic palettes
        light_themes = [
            _valid_light_theme(),
            {
                "mode": "Light",
                "seeds": {
                    "background": "#ffffff",
                    "foreground": "#111827",
                    "primary": "#2563eb",
                    "card": "#ffffff",
                },
            },
            {
                "mode": "light",
                "seeds": {
                    "background": "#ebe6dc",
                    "foreground": "#24211c",
                    "primary": "#9a3412",
                    "card": "#faf7f2",
                },
            },
        ]
        for idx, theme in enumerate(light_themes):
            with self.subTest(light_theme=idx):
                pal = frame_showcase_gif.resolve_theme_palette(theme)
                self.assertTrue(pal.is_light)
                self.assertGreaterEqual(frame_showcase_gif.contrast_ratio(pal.muted, pal.card), 4.7)
                self.assertGreaterEqual(frame_showcase_gif.contrast_ratio(pal.muted, pal.recessed), 4.7)

        # Distinct recessed surface on #000000 (dark) and #ffffff (light) cards
        black_pal = frame_showcase_gif.resolve_theme_palette(
            {
                "mode": "dark",
                "seeds": {"background": "#000000", "card": "#000000", "foreground": "#f8fafc", "primary": "#60a5fa"},
            }
        )
        self.assertNotEqual(black_pal.recessed, black_pal.card)
        self.assertGreaterEqual(max(black_pal.recessed), 8)

        white_pal = frame_showcase_gif.resolve_theme_palette(
            {
                "mode": "light",
                "seeds": {"background": "#ffffff", "card": "#ffffff", "foreground": "#0f172a", "primary": "#2563eb"},
            }
        )
        self.assertNotEqual(white_pal.recessed, white_pal.card)
        self.assertLessEqual(min(white_pal.recessed), 243)

        # Mode inference fallback when omitted, border fallback when cardBorder omitted, homeGlow fallback to primary
        inferred_light = frame_showcase_gif.resolve_theme_palette(
            {
                "seeds": {
                    "background": "#f2f0ec",
                    "foreground": "#1f2430",
                    "primary": "#2563eb",
                    "border": "#334455",
                }
            }
        )
        self.assertTrue(inferred_light.is_light)
        self.assertEqual(inferred_light.home_glow_rgb, (37, 99, 235))
        self.assertEqual(inferred_light.home_glow_alpha_scale, 1.0)
        self.assertEqual(inferred_light.window_border, (51, 68, 85, 185))
        self.assertEqual(inferred_light.card_border, (51, 68, 85, 215))
        self.assertGreaterEqual(
            frame_showcase_gif.contrast_ratio(inferred_light.placeholder, inferred_light.recessed),
            3.6,
        )

    def test_build_antigravity_home_fade_mask_dimensions_and_stops(self) -> None:
        mask = frame_showcase_gif.build_antigravity_home_fade_mask()
        self.assertEqual(mask.size, (1184, 648))
        self.assertEqual(mask.mode, "L")

        stops = [
            (0.00, 1.00),
            (0.12, 1.00),
            (0.35, 0.60),
            (0.55, 0.25),
            (0.72, 0.07),
            (0.85, 0.00),
            (1.00, 0.00),
        ]
        for frac, expected_alpha in stops:
            y = round(frac * (648 - 1))
            actual = mask.getpixel((0, y))
            self.assertEqual(actual, mask.getpixel((1183, y)))
            self.assertLessEqual(
                abs(actual - round(expected_alpha * 255)),
                1,
                msg=f"Stop {frac:.0%} at y={y}: got {actual}, expected ~{round(expected_alpha * 255)}",
            )

        # Monotonically non-increasing from top to bottom
        col = [mask.getpixel((0, y)) for y in range(648)]
        self.assertEqual(col, sorted(col, reverse=True))

    def test_fit_object_cover_compositing_and_nearest_neighbor(self) -> None:
        # RGBA transparency composited over bg (no red bleed) + crisp nearest-neighbor scaling
        src = Image.new("RGBA", (40, 10), (255, 0, 0, 0))
        # Paint center 10x10 band opaque green so after cover-scaling (80x20) and center-crop (20x20)
        # the cropped output matches the center band cleanly.
        for x in range(15, 25):
            for y in range(10):
                src.putpixel((x, y), (0, 200, 50, 255))
        # Leave leftmost & rightmost of the center 20x20 region transparent to test bg compositing
        for x in range(15, 17):
            for y in range(10):
                src.putpixel((x, y), (255, 0, 0, 0))

        bg = (12, 24, 36)
        covered = frame_showcase_gif.fit_object_cover(src, 20, 20, bg=bg)
        self.assertEqual(covered.size, (20, 20))
        self.assertEqual(covered.mode, "RGB")
        # Transparent pixel composited over bg
        self.assertEqual(covered.getpixel((1, 10)), bg)
        # Opaque pixel preserved crisply (nearest-neighbor, no interpolation tint)
        self.assertEqual(covered.getpixel((10, 10)), (0, 200, 50))
        # Every pixel must be strictly either bg or exact green (proving nearest-neighbor)
        colors = covered.getcolors()
        assert colors is not None
        unique_pixels = {rgb for _count, rgb in colors}
        self.assertEqual(unique_pixels, {bg, (0, 200, 50)})

        # LA and palette-transparency images also composite over bg cleanly
        la_img = Image.new("LA", (8, 8), (255, 0))
        self.assertEqual(frame_showcase_gif.fit_object_cover(la_img, 8, 8, bg=bg).getpixel((4, 4)), bg)

        pal_img = Image.new("P", (8, 8), 0)
        pal_img.putpalette([255, 0, 255] + [0] * (256 * 3 - 3))
        pal_img.info["transparency"] = 0
        self.assertEqual(frame_showcase_gif.fit_object_cover(pal_img, 8, 8, bg=bg).getpixel((4, 4)), bg)

        # Tall image cover-cropping
        tall = Image.new("RGB", (10, 40), (9, 18, 27))
        tall_cov = frame_showcase_gif.fit_object_cover(tall, 20, 20, bg=bg)
        self.assertEqual(tall_cov.size, (20, 20))

    def test_truncate_to_width_greeting_pill_and_ui_overlay_bounds(self) -> None:
        scratch = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
        draw = ImageDraw.Draw(scratch)
        font = frame_showcase_gif._load_font(self.font_path, 24)

        self.assertEqual(frame_showcase_gif._truncate_to_width(draw, "   \n\t ", font, 200), "")
        self.assertEqual(frame_showcase_gif._truncate_to_width(draw, "Hello\nworld", font, 500), "Hello world")
        self.assertEqual(frame_showcase_gif._truncate_to_width(draw, "Hello", font, 0), "")
        self.assertEqual(frame_showcase_gif._truncate_to_width(draw, "Hello", font, 1), "")

        long_text = "ExtremelyLongModelOrGreetingLabel " * 25
        truncated = frame_showcase_gif._truncate_to_width(draw, long_text, font, 180)
        self.assertTrue(truncated.endswith("…"))
        self.assertLessEqual(draw.textlength(truncated, font=font), 180)

        dark_pal = frame_showcase_gif.resolve_theme_palette(_valid_dark_theme())
        light_pal = frame_showcase_gif.resolve_theme_palette(_valid_light_theme())
        max_pill_w = frame_showcase_gif.WIN_W - 128

        for pal in (dark_pal, light_pal):
            for greeting in ("", "  \n\t ", "Short", "A" * 500, "Very long pixel greeting " * 40):
                pill_rect, pill_mask, pill_surface = frame_showcase_gif.build_greeting_pill(
                    pal, greeting, self.font_path
                )
                px, _py, pw, ph, _pr = pill_rect
                self.assertGreaterEqual(pw, 160)
                self.assertLessEqual(pw, max_pill_w)
                self.assertGreaterEqual(px, 64)
                self.assertLessEqual(px + pw, frame_showcase_gif.WIN_W - 64)
                self.assertEqual(pill_mask.size, (pw, ph))
                self.assertEqual(pill_surface.size, (pw, ph))

            base_rect, _, _ = frame_showcase_gif.build_greeting_pill(pal, "Hello", self.font_path)
            for model, effort in (
                ("UltraLongModelName " * 30, "UltraLongEffortLabel " * 30),
                ("UltraLongModelName " * 30, ""),
                ("", "UltraLongEffortLabel " * 30),
                ("", ""),
            ):
                overlay = frame_showcase_gif.build_ui_overlay(pal, base_rect, model, effort, self.font_path)
                self.assertEqual(overlay.size, (frame_showcase_gif.WIN_W, frame_showcase_gif.WIN_H))
                self.assertEqual(overlay.mode, "RGBA")

    def test_cli_dark_and_light_gif_and_error_paths(self) -> None:
        if shutil.which("ffmpeg") is None:
            self.skipTest("ffmpeg is required for frame_showcase_gif.py end-to-end CLI tests")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            frames_dir = root / "frames"
            frames_dir.mkdir()
            # Tiny 2-frame 160x90 fixture for fast end-to-end execution
            f0 = Image.new("RGB", (160, 90), (22, 34, 68))
            ImageDraw.Draw(f0).rectangle([20, 20, 60, 50], fill=(240, 180, 60))
            f0.save(frames_dir / "frame_0.png", format="PNG")
            f1 = Image.new("RGB", (160, 90), (26, 40, 78))
            ImageDraw.Draw(f1).rectangle([24, 20, 64, 50], fill=(250, 200, 90))
            f1.save(frames_dir / "frame_1.png", format="PNG")

            dark_theme_path = root / "dark.json"
            dark_theme_path.write_text(json.dumps(_valid_dark_theme()), encoding="utf-8")

            light_theme_path = root / "light.json"
            light_theme_path.write_text(
                "// Light JSONC theme\n" + json.dumps(_valid_light_theme()).replace("}\n}", "},\n}"),
                encoding="utf-8",
            )

            # Valid dark GIF
            dark_gif = root / "dark_out.gif"
            res_d = _run_cli(
                "frame_showcase_gif.py",
                [
                    "--frames-dir",
                    str(frames_dir),
                    "--theme",
                    str(dark_theme_path),
                    "--out",
                    str(dark_gif),
                    "--fps",
                    "10",
                    "--colors",
                    "64",
                    "--font",
                    self.font_path,
                ],
            )
            self.assertEqual(res_d.returncode, 0, msg=res_d.stdout + res_d.stderr)
            self.assertNotIn("Traceback", res_d.stderr)
            self.assertTrue(dark_gif.is_file())
            with Image.open(dark_gif) as im:
                self.assertEqual(im.size, (1280, 720))
                self.assertTrue(getattr(im, "is_animated", False))
                self.assertEqual(getattr(im, "n_frames", 1), 2)

            # Valid light GIF
            light_gif = root / "light_out.gif"
            res_l = _run_cli(
                "frame_showcase_gif.py",
                [
                    "--frames-dir",
                    str(frames_dir),
                    "--theme",
                    str(light_theme_path),
                    "--out",
                    str(light_gif),
                    "--fps",
                    "10",
                    "--colors",
                    "64",
                    "--font",
                    self.font_path,
                ],
            )
            self.assertEqual(res_l.returncode, 0, msg=res_l.stdout + res_l.stderr)
            self.assertNotIn("Traceback", res_l.stderr)
            self.assertTrue(light_gif.is_file())
            with Image.open(light_gif) as im:
                self.assertEqual(im.size, (1280, 720))
                self.assertTrue(getattr(im, "is_animated", False))
                self.assertEqual(getattr(im, "n_frames", 1), 2)

            # Error paths (clean ERROR: + non-zero exit + zero tracebacks)
            bad_theme = root / "malformed.json"
            bad_theme.write_text('{"id": "bad", /* unterminated', encoding="utf-8")
            list_theme = root / "list_theme.json"
            list_theme.write_text("[1, 2, 3]", encoding="utf-8")
            out_dir = root / "dir_as_out"
            out_dir.mkdir()
            dummy_out = root / "err.gif"

            mismatch_dir = root / "mismatch_frames"
            mismatch_dir.mkdir()
            _save_solid_png(mismatch_dir / "frame_0.png", (32, 32), (10, 20, 30))
            _save_solid_png(mismatch_dir / "frame_1.png", (64, 32), (10, 20, 30))

            corrupt_dir = root / "corrupt_frames"
            corrupt_dir.mkdir()
            (corrupt_dir / "frame_0.png").write_bytes(b"corrupt")

            error_cases = [
                (
                    "max-mb=nan",
                    [
                        "--frames-dir",
                        str(frames_dir),
                        "--theme",
                        str(dark_theme_path),
                        "--out",
                        str(dummy_out),
                        "--max-mb",
                        "nan",
                    ],
                ),
                (
                    "max-mb=inf",
                    [
                        "--frames-dir",
                        str(frames_dir),
                        "--theme",
                        str(dark_theme_path),
                        "--out",
                        str(dummy_out),
                        "--max-mb",
                        "inf",
                    ],
                ),
                (
                    "max-mb=0",
                    [
                        "--frames-dir",
                        str(frames_dir),
                        "--theme",
                        str(dark_theme_path),
                        "--out",
                        str(dummy_out),
                        "--max-mb",
                        "0",
                    ],
                ),
                (
                    "max-mb=-1",
                    [
                        "--frames-dir",
                        str(frames_dir),
                        "--theme",
                        str(dark_theme_path),
                        "--out",
                        str(dummy_out),
                        "--max-mb",
                        "-1",
                    ],
                ),
                (
                    "fps=0",
                    [
                        "--frames-dir",
                        str(frames_dir),
                        "--theme",
                        str(dark_theme_path),
                        "--out",
                        str(dummy_out),
                        "--fps",
                        "0",
                    ],
                ),
                (
                    "fps=101",
                    [
                        "--frames-dir",
                        str(frames_dir),
                        "--theme",
                        str(dark_theme_path),
                        "--out",
                        str(dummy_out),
                        "--fps",
                        "101",
                    ],
                ),
                (
                    "colors=1",
                    [
                        "--frames-dir",
                        str(frames_dir),
                        "--theme",
                        str(dark_theme_path),
                        "--out",
                        str(dummy_out),
                        "--colors",
                        "1",
                    ],
                ),
                (
                    "colors=257",
                    [
                        "--frames-dir",
                        str(frames_dir),
                        "--theme",
                        str(dark_theme_path),
                        "--out",
                        str(dummy_out),
                        "--colors",
                        "257",
                    ],
                ),
                (
                    "missing frames dir",
                    ["--frames-dir", str(root / "nope"), "--theme", str(dark_theme_path), "--out", str(dummy_out)],
                ),
                (
                    "malformed jsonc",
                    ["--frames-dir", str(frames_dir), "--theme", str(bad_theme), "--out", str(dummy_out)],
                ),
                (
                    "non-object json",
                    ["--frames-dir", str(frames_dir), "--theme", str(list_theme), "--out", str(dummy_out)],
                ),
                (
                    "out is dir",
                    ["--frames-dir", str(frames_dir), "--theme", str(dark_theme_path), "--out", str(out_dir)],
                ),
                (
                    "missing font",
                    [
                        "--frames-dir",
                        str(frames_dir),
                        "--theme",
                        str(dark_theme_path),
                        "--out",
                        str(dummy_out),
                        "--font",
                        str(root / "nope.ttf"),
                    ],
                ),
                (
                    "size mismatch",
                    [
                        "--frames-dir",
                        str(mismatch_dir),
                        "--theme",
                        str(dark_theme_path),
                        "--out",
                        str(dummy_out),
                        "--font",
                        self.font_path,
                    ],
                ),
                (
                    "corrupt png",
                    [
                        "--frames-dir",
                        str(corrupt_dir),
                        "--theme",
                        str(dark_theme_path),
                        "--out",
                        str(dummy_out),
                        "--font",
                        self.font_path,
                    ],
                ),
            ]
            for label, cli_args in error_cases:
                with self.subTest(case=label):
                    res = _run_cli("frame_showcase_gif.py", cli_args)
                    self.assertNotEqual(res.returncode, 0)
                    combined = res.stdout + res.stderr
                    self.assertIn("ERROR:", combined)
                    self.assertNotIn("Traceback", combined)

            # Exceeding --max-mb fails cleanly and cleans up intermediate temp gif file
            tiny_limit_dir = root / "tiny_limit"
            tiny_limit_out = tiny_limit_dir / "too_big.gif"
            res_lim = _run_cli(
                "frame_showcase_gif.py",
                [
                    "--frames-dir",
                    str(frames_dir),
                    "--theme",
                    str(dark_theme_path),
                    "--out",
                    str(tiny_limit_out),
                    "--fps",
                    "10",
                    "--colors",
                    "32",
                    "--max-mb",
                    "0.0001",
                    "--font",
                    self.font_path,
                ],
            )
            self.assertNotEqual(res_lim.returncode, 0)
            combined_lim = res_lim.stdout + res_lim.stderr
            self.assertIn("ERROR:", combined_lim)
            self.assertNotIn("Traceback", combined_lim)
            self.assertFalse(tiny_limit_out.exists())
            self.assertEqual(list(tiny_limit_dir.iterdir()), [])


class TestSeededFuzz(unittest.TestCase):
    """Deterministic seeded fuzz and property tests (strictly offline, bounded)."""

    SEED = 20261225

    @staticmethod
    def _rand_json_value(rng: random.Random, depth: int = 0) -> object:
        if depth >= 3:
            choice = rng.randrange(4)
        else:
            choice = rng.randrange(6)
        if choice == 0:
            return rng.choice([None, True, False])
        if choice == 1:
            return rng.randint(-999, 999)
        if choice == 2:
            tokens = ["a", "b", "//", "/*", "*/", ",", "}", "]", '"', "\\", " ", "\t", "https://x.y/*z*/"]
            return "".join(rng.choices(tokens, k=rng.randint(0, 6)))
        if choice == 3:
            return round(rng.uniform(-50.0, 50.0), 2)
        if choice == 4:
            return [TestSeededFuzz._rand_json_value(rng, depth + 1) for _ in range(rng.randint(0, 4))]
        return {
            f"k{i}_{rng.choice(['x', '//', '/*'])}": TestSeededFuzz._rand_json_value(rng, depth + 1)
            for i in range(rng.randint(0, 4))
        }

    @staticmethod
    def _render_jsonc(rng: random.Random, val: object) -> str:
        def maybe_comment() -> str:
            roll = rng.randrange(5)
            if roll == 0:
                return " // line note /* ignored\n"
            if roll == 1:
                return " /* inline // note */ "
            if roll == 2:
                return " /* multi\nline */ "
            return " "

        if isinstance(val, dict):
            if not val:
                return "{" + maybe_comment() + "}"
            parts = []
            for k, v in val.items():
                parts.append(f"{json.dumps(k)}:{maybe_comment()}{TestSeededFuzz._render_jsonc(rng, v)}")
            trailing = "," if rng.random() < 0.6 else ""
            return "{" + maybe_comment() + ("," + maybe_comment()).join(parts) + trailing + maybe_comment() + "}"
        if isinstance(val, list):
            if not val:
                return "[" + maybe_comment() + "]"
            parts = [TestSeededFuzz._render_jsonc(rng, v) for v in val]
            trailing = "," if rng.random() < 0.6 else ""
            return "[" + maybe_comment() + ("," + maybe_comment()).join(parts) + trailing + maybe_comment() + "]"
        return json.dumps(val)

    def test_fuzz_strip_jsonc_250_inputs(self) -> None:
        rng = random.Random(self.SEED)

        # 125 randomized valid JSONC round-trips
        for i in range(125):
            data = self._rand_json_value(rng)
            doc = self._render_jsonc(rng, data)
            stripped = _theme_utils.strip_jsonc(doc)
            self.assertEqual(json.loads(stripped), data, msg=f"Round-trip mismatch on iter {i}: {doc!r}")

        # 125 malformed / randomly mutated JSONC inputs never crash with unhandled exceptions
        alphabet = [
            "{",
            "}",
            "[",
            "]",
            '"',
            "\\",
            "/",
            "*",
            ",",
            ":",
            "\n",
            "\r",
            " ",
            "a",
            "1",
            "/*",
            "*/",
            "//",
            '\\"',
            "\\\\",
            "/*/",
        ]
        for i in range(125):
            if i % 2 == 0:
                sample = "".join(rng.choices(alphabet, k=rng.randint(0, 80)))
            else:
                base = self._render_jsonc(rng, self._rand_json_value(rng))
                cut_a = rng.randint(0, len(base))
                cut_b = rng.randint(cut_a, len(base))
                sample = base[:cut_a] + "".join(rng.choices(alphabet, k=rng.randint(1, 6))) + base[cut_b:]
            try:
                stripped = _theme_utils.strip_jsonc(sample)
            except ValueError as exc:
                self.assertIn("Unterminated block comment", str(exc))
                continue
            self.assertIsInstance(stripped, str)
            try:
                json.loads(stripped)
            except (ValueError, RecursionError):
                pass

    def test_fuzz_parse_hex_color_250_inputs(self) -> None:
        rng = random.Random(self.SEED + 1)
        hex_chars = "0123456789abcdefABCDEF"
        junk_chars = "0123456789abcdefABCDEFghxyz# \t\n\r!@$"

        for i in range(250):
            kind = i % 5
            if kind == 0:
                # Valid #rgb
                digits = "".join(rng.choices(hex_chars, k=3))
                pad_l = " " * rng.randint(0, 2)
                pad_r = rng.choice(["", " ", "\t", "\n"])
                raw: object = f"{pad_l}#{digits}{pad_r}"
                expected = (*tuple(int(c * 2, 16) for c in digits), 255)
                self.assertEqual(_theme_utils.parse_hex_color(raw, allow_alpha=False), expected)
                self.assertEqual(_theme_utils.parse_hex_color(raw, allow_alpha=True), expected)
            elif kind == 1:
                # Valid #rrggbb
                digits = "".join(rng.choices(hex_chars, k=6))
                raw = f"#{digits}"
                expected = (int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16), 255)
                self.assertEqual(_theme_utils.parse_hex_color(raw, allow_alpha=False), expected)
                self.assertEqual(_theme_utils.parse_hex_color(raw, allow_alpha=True), expected)
            elif kind == 2:
                # Valid #rrggbbaa
                digits = "".join(rng.choices(hex_chars, k=8))
                raw = f"#{digits}"
                expected = (
                    int(digits[0:2], 16),
                    int(digits[2:4], 16),
                    int(digits[4:6], 16),
                    int(digits[6:8], 16),
                )
                self.assertIsNone(_theme_utils.parse_hex_color(raw, allow_alpha=False))
                self.assertEqual(_theme_utils.parse_hex_color(raw, allow_alpha=True), expected)
            elif kind == 3:
                # Random string
                raw = "".join(rng.choices(junk_chars, k=rng.randint(0, 12)))
                for allow_alpha in (False, True):
                    res = _theme_utils.parse_hex_color(raw, allow_alpha=allow_alpha)
                    if res is not None:
                        self.assertEqual(len(res), 4)
                        self.assertTrue(all(isinstance(c, int) and 0 <= c <= 255 for c in res))
                        if not allow_alpha:
                            self.assertEqual(res[3], 255)
            else:
                # Non-string values
                raw = rng.choice([None, rng.randint(-100, 100), rng.random(), True, False, ["#fff"], {"a": 1}])
                self.assertIsNone(_theme_utils.parse_hex_color(raw, allow_alpha=False))
                self.assertIsNone(_theme_utils.parse_hex_color(raw, allow_alpha=True))

    def test_fuzz_resolve_theme_palette_150_dicts(self) -> None:
        rng = random.Random(self.SEED + 2)
        hex_chars = "0123456789abcdefABCDEF"

        def rand_color_val() -> object:
            r = rng.randrange(7)
            if r == 0:
                return "#" + "".join(rng.choices(hex_chars, k=3))
            if r == 1:
                return "#" + "".join(rng.choices(hex_chars, k=6))
            if r == 2:
                return "#" + "".join(rng.choices(hex_chars, k=8))
            if r == 3:
                return "#zzzzzz"
            if r == 4:
                return ""
            if r == 5:
                return None
            return rng.choice([123, True, ["#fff"], {"r": 1}])

        seed_keys = ("background", "foreground", "primary", "card", "homeGlow", "border", "cardBorder", "extra")
        modes: list[object] = ["dark", "light", "Light", "DARK", "  dark ", "invalid", "", None, 42, True]

        for i in range(150):
            theme: dict[str, object] = {}
            if rng.random() < 0.85:
                theme["mode"] = rng.choice(modes)
            seed_shape = rng.randrange(10)
            if seed_shape == 0:
                theme["seeds"] = None
            elif seed_shape == 1:
                theme["seeds"] = ["#000", "#fff"]
            elif seed_shape > 1:
                theme["seeds"] = {k: rand_color_val() for k in seed_keys if rng.random() < 0.7}

            pal = frame_showcase_gif.resolve_theme_palette(theme)
            self.assertIsInstance(pal.is_light, bool, msg=f"iter {i}")
            for rgb_field in (
                pal.bg,
                pal.card,
                pal.recessed,
                pal.fg,
                pal.muted,
                pal.placeholder,
                pal.home_glow_rgb,
                pal.shadow_rgb,
                pal.voice_icon_fg,
            ):
                self.assertEqual(len(rgb_field), 3)
                self.assertTrue(
                    all(isinstance(c, int) and 0 <= c <= 255 for c in rgb_field), msg=f"iter {i}: {rgb_field}"
                )
            for rgba_field in (pal.window_border, pal.card_border, pal.pill_border, pal.input_border):
                self.assertEqual(len(rgba_field), 4)
                self.assertTrue(
                    all(isinstance(c, int) and 0 <= c <= 255 for c in rgba_field), msg=f"iter {i}: {rgba_field}"
                )
            self.assertTrue(math.isfinite(pal.home_glow_alpha_scale))
            self.assertGreaterEqual(pal.home_glow_alpha_scale, 0.45)
            self.assertLessEqual(pal.home_glow_alpha_scale, 1.0)

    def test_fuzz_cumulative_durations_ms_100_pairs(self) -> None:
        rng = random.Random(self.SEED + 3)
        for _ in range(100):
            count = rng.randint(1, 300)
            fps = rng.randint(1, 1000)
            durs = encode_webp.cumulative_durations_ms(count, fps)
            self.assertEqual(len(durs), count)
            self.assertTrue(all(isinstance(d, int) and d >= 1 for d in durs))
            self.assertEqual(sum(durs), round(count * 1000.0 / fps))


if __name__ == "__main__":
    unittest.main()
