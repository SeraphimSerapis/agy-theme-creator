"""Shared JSONC, color parsing, and numbered-frame helpers for Pixel Theme Studio."""

from __future__ import annotations

import json
import re
from pathlib import Path

CORE_SEEDS = {"background", "foreground", "primary", "primaryForeground", "codeForeground"}
HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
FRAME_RE = re.compile(r"^frame_(\d+)\.png$")
MAX_JSON_DEPTH = 128


class _JsoncSyntaxError(ValueError):
    """Internal ValueError subclass preserving 1-based line and column for formatting."""

    def __init__(self, msg: str, lineno: int, colno: int) -> None:
        super().__init__(f"{lineno}:{colno}: {msg}")
        self.msg = msg
        self.lineno = lineno
        self.colno = colno


def _format_parse_error(filename: str, raw: str, lineno: int, colno: int, msg: str) -> str:
    """Format a JSON/JSONC parse error with filename:line:col and a concise source snippet + caret."""
    header = f"{filename}:{lineno}:{colno}: {msg}"
    lines = raw.split("\n")
    if not (1 <= lineno <= len(lines)):
        return header
    line_text = lines[lineno - 1].rstrip("\r").replace("\t", " ")
    if not line_text:
        return header

    idx = max(0, min(colno - 1, len(line_text)))
    max_width = 100
    if len(line_text) <= max_width:
        snippet = line_text
        caret_pos = idx
    else:
        window = 80
        start = max(0, idx - window // 2)
        end = min(len(line_text), start + window)
        start = max(0, end - window)
        prefix = "..." if start > 0 else ""
        suffix = "..." if end < len(line_text) else ""
        snippet = f"{prefix}{line_text[start:end]}{suffix}"
        caret_pos = len(prefix) + (idx - start)

    return f"{header}\n  {snippet}\n  {' ' * caret_pos}^"


def strip_jsonc(text: str) -> str:
    """Strip // and /* */ comments and trailing commas from JSONC while preserving strings and line/col alignment."""
    out: list[str] = []
    i = 0
    n = len(text)
    in_str = False
    esc = False
    line = 1
    col = 1
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            if ch == "\n":
                line += 1
                col = 1
            else:
                col += 1
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            col += 1
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            col += 2
            while i < n and text[i] not in "\r\n":
                i += 1
                col += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            start_line, start_col = line, col
            out.append("  ")
            i += 2
            col += 2
            closed = False
            while i < n:
                if i + 1 < n and text[i] == "*" and text[i + 1] == "/":
                    out.append("  ")
                    i += 2
                    col += 2
                    closed = True
                    break
                c = text[i]
                if c == "\n":
                    out.append("\n")
                    line += 1
                    col = 1
                elif c == "\r":
                    out.append("\r")
                    col += 1
                else:
                    out.append(" ")
                    col += 1
                i += 1
            if not closed:
                raise _JsoncSyntaxError("Unterminated block comment", start_line, start_col)
            continue
        out.append(ch)
        if ch == "\n":
            line += 1
            col = 1
        else:
            col += 1
        i += 1

    # Remove trailing commas before } or ] outside strings, preserving column positions
    cleaned = "".join(out)
    res: list[str] = []
    i = 0
    n = len(cleaned)
    in_str = False
    esc = False
    last_non_ws = ""
    while i < n:
        ch = cleaned[i]
        if in_str:
            res.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
                last_non_ws = '"'
            i += 1
            continue
        if ch == '"':
            in_str = True
            res.append(ch)
            i += 1
            continue
        if ch == "," and last_non_ws not in {"", "{", "[", ","}:
            j = i + 1
            while j < n and cleaned[j] in " \t\r\n":
                j += 1
            if j < n and cleaned[j] in "}]":
                res.append(" ")
                i += 1
                continue
        res.append(ch)
        if ch not in " \t\r\n":
            last_non_ws = ch
        i += 1
    return "".join(res)


def _check_json_depth(text: str, max_depth: int = MAX_JSON_DEPTH) -> None:
    """Reject pathologically nested JSON consistently across Python versions."""
    depth = 0
    in_str = False
    esc = False
    for ch in text:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            depth += 1
            if depth > max_depth:
                raise RecursionError("JSON nesting depth exceeded")
        elif ch in "}]" and depth > 0:
            depth -= 1


def load_jsonc(path: Path) -> object:
    """Parse a JSONC file (handling UTF-8 BOM and deep nesting) with helpful error context."""
    raw = path.read_text(encoding="utf-8-sig")
    try:
        cleaned = strip_jsonc(raw)
        _check_json_depth(cleaned)
        return json.loads(cleaned)
    except _JsoncSyntaxError as exc:
        raise ValueError(_format_parse_error(path.name, raw, exc.lineno, exc.colno, exc.msg)) from exc
    except json.JSONDecodeError as exc:
        raise ValueError(_format_parse_error(path.name, raw, exc.lineno, exc.colno, exc.msg)) from exc
    except RecursionError as exc:
        raise ValueError(f"{path.name}: JSON nesting depth exceeded") from exc


def parse_hex_color(value: object, *, allow_alpha: bool) -> tuple[int, int, int, int] | None:
    """Validate and parse #rgb, #rrggbb, or (if allow_alpha) #rrggbbaa into (r, g, b, a)."""
    if not isinstance(value, str):
        return None
    s = value.strip()
    if not HEX_RE.match(s):
        return None
    h = s[1:]
    if len(h) == 3:
        r, g, b = (int(c * 2, 16) for c in h)
        return (r, g, b, 255)
    if len(h) == 6:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255)
    if len(h) == 8:
        if not allow_alpha:
            return None
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16))
    return None


def composite_over(fg: tuple[int, int, int, int], bg: tuple[int, int, int]) -> tuple[int, int, int]:
    """Composite an RGBA color over an opaque RGB backing surface."""
    a = fg[3] / 255.0
    return (
        round(fg[0] * a + bg[0] * (1.0 - a)),
        round(fg[1] * a + bg[1] * (1.0 - a)),
        round(fg[2] * a + bg[2] * (1.0 - a)),
    )


def list_numbered_frames(frames_dir: Path) -> list[Path]:
    """Return frame_<digits>.png files sorted numerically, rejecting duplicates or gaps."""
    frames_dir = Path(frames_dir)
    if not frames_dir.exists():
        raise ValueError(f"Frames directory does not exist: {frames_dir}")
    if not frames_dir.is_dir():
        raise ValueError(f"Frames path is not a directory: {frames_dir}")
    matched: list[tuple[int, Path]] = []
    for p in frames_dir.iterdir():
        if not p.is_file():
            continue
        m = FRAME_RE.match(p.name)
        if m:
            matched.append((int(m.group(1)), p))
    if not matched:
        raise ValueError(f"No frame_<digits>.png files found in {frames_dir}")
    matched.sort(key=lambda pair: pair[0])
    indices = [idx for idx, _ in matched]
    if len(set(indices)) != len(indices):
        raise ValueError(f"Duplicate frame indices in {frames_dir}")
    expected = list(range(indices[0], indices[0] + len(indices)))
    if indices != expected:
        raise ValueError(f"Non-contiguous frame indices in {frames_dir}: expected {expected[0]}..{expected[-1]}")
    return [p for _, p in matched]
