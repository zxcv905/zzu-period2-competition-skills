#!/usr/bin/env python3
"""Deterministic font measurement, wrapping, contain fitting and PNG checks."""
from __future__ import annotations

import math
import os
import re
import shutil
import struct
import subprocess
import unicodedata
import zlib
from functools import lru_cache
from pathlib import Path
from typing import Any

EMU_PER_PT = 12700
EMU_PER_INCH = 914400

try:  # Optional accelerators; standard-library fallbacks are always present.
    from fontTools.ttLib import TTFont  # type: ignore
except ImportError:  # pragma: no cover - exercised by import-blocking tests
    TTFont = None
try:
    from PIL import Image  # type: ignore
except ImportError:  # pragma: no cover
    Image = None


@lru_cache(maxsize=32)
def discover_font(family: str = "Liberation Sans") -> tuple[str | None, str]:
    """Return an actual local font file and disclose fontconfig substitution."""
    candidates = []
    requested = os.environ.get("DECK_ENGINE_FONT", family)
    for name in (requested, "Liberation Sans", "DejaVu Sans", "Noto Sans CJK SC", "Arial"):
        if not name:
            continue
        if Path(name).is_file():
            return str(Path(name).resolve()), "explicit_file"
        if shutil.which("fc-match"):
            try:
                proc = subprocess.run(
                    ["fc-match", "-f", "%{file}\n%{family}", name], stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, check=False, timeout=5, text=True,
                )
                lines = proc.stdout.strip().splitlines()
                if proc.returncode == 0 and lines and Path(lines[0]).is_file():
                    actual_family = lines[1] if len(lines) > 1 else name
                    candidates.append((lines[0], name, actual_family))
            except (OSError, subprocess.TimeoutExpired):
                pass
    if candidates:
        actual, matched, actual_family = candidates[0]
        normalize = lambda value: re.sub(r"[^a-z0-9]", "", value.casefold())
        requested_names = {normalize(part) for part in requested.split(",") if part.strip()}
        actual_names = {normalize(part) for part in actual_family.split(",") if part.strip()}
        exact = matched == requested and bool(requested_names.intersection(actual_names))
        method = "fc-match" if exact else f"substitute:{requested}->{actual_family}"
        return actual, method
    return None, "character_metrics_fallback"


@lru_cache(maxsize=8)
def _glyph_widths(font_path: str, sample: str) -> dict[str, float]:
    if TTFont is None:
        return {}
    try:
        font = TTFont(font_path, lazy=True)
        cmap = font.getBestCmap() or {}
        units = float(font["head"].unitsPerEm)
        hmtx = font["hmtx"].metrics
        result = {}
        for char in set(sample):
            glyph = cmap.get(ord(char))
            if glyph and glyph in hmtx:
                result[char] = float(hmtx[glyph][0]) / units
        font.close()
        return result
    except Exception:
        return {}


def char_em_width(char: str, glyph_metrics: dict[str, float]) -> float:
    if char in glyph_metrics:
        return glyph_metrics[char]
    if char == "\t":
        return 1.2
    if char.isspace():
        return 0.30
    if unicodedata.east_asian_width(char) in ("W", "F"):
        return 1.0
    category = unicodedata.category(char)
    if category.startswith("M"):
        return 0.0
    if char in "iljI.,'`:;!|":
        return 0.30
    if char in "MW@#%&":
        return 0.85
    return 0.56


def text_width_pt(text: str, size_pt: float, font_path: str | None = None) -> float:
    metrics = _glyph_widths(font_path, text) if font_path else {}
    return sum(char_em_width(char, metrics) for char in str(text)) * size_pt


def _tokens(text: str) -> list[str]:
    """Keep Latin words intact but permit wrapping CJK at each character."""
    tokens: list[str] = []
    buffer = ""
    for char in text:
        if unicodedata.east_asian_width(char) in ("W", "F"):
            if buffer:
                tokens.append(buffer)
                buffer = ""
            tokens.append(char)
        elif char.isspace():
            if buffer:
                tokens.append(buffer)
                buffer = ""
            tokens.append(" ")
        else:
            buffer += char
    if buffer:
        tokens.append(buffer)
    return tokens or [""]


def wrapped_lines(text: str, size_pt: float, width_pt: float, font_path: str | None = None) -> list[str]:
    text = str(text or "")
    if not text:
        return [""]
    lines: list[str] = []
    current = ""
    for token in _tokens(text):
        candidate = current + token
        if current and text_width_pt(candidate.rstrip(), size_pt, font_path) > width_pt:
            lines.append(current.rstrip())
            current = token.lstrip()
            if text_width_pt(current, size_pt, font_path) > width_pt:
                # Last-resort grapheme-safe character wrap for a long URL/token.
                fragment = ""
                for char in current:
                    if fragment and text_width_pt(fragment + char, size_pt, font_path) > width_pt:
                        lines.append(fragment)
                        fragment = char
                    else:
                        fragment += char
                current = fragment
        else:
            current = candidate
    if current or not lines:
        lines.append(current.rstrip())
    return lines


def measure_box(paragraphs: list[str], size_pt: float, width_emu: int, height_emu: int,
                font_path: str | None = None) -> dict[str, Any]:
    width_pt = max(1.0, width_emu / EMU_PER_PT - 14.4)  # default L/R text margins
    height_pt = max(1.0, height_emu / EMU_PER_PT - 7.2)
    counts = [len(wrapped_lines(str(p), size_pt, width_pt, font_path)) for p in (paragraphs or [""])]
    line_height = size_pt * 1.20
    paragraph_space = size_pt * 0.22 * max(0, len(paragraphs) - 1)
    needed = sum(counts) * line_height + paragraph_space
    return {
        "lines_per_paragraph": counts, "required_height_pt": round(needed, 2),
        "available_height_pt": round(height_pt, 2), "available_width_pt": round(width_pt, 2),
        "overflow_pt": round(max(0.0, needed - height_pt), 2),
        "fits": needed <= height_pt + 0.05,
    }


def fit_text(paragraphs: list[str], width_emu: int, height_emu: int, start_pt: float,
             minimum_pt: float, font_path: str | None = None) -> dict[str, Any]:
    """Shrink by at most 4 pt; never use PowerPoint auto-fit.

    The returned final text size may still be too large.  Callers must then mark
    the case incomplete or use slides explicitly split by the Agent in the spec.
    """
    start = float(start_pt)
    minimum = float(minimum_pt)
    lowest = max(minimum, start - 4.0)
    candidates = []
    size = start
    while size > lowest + 1e-6:
        candidates.append(round(size, 2))
        size -= 1.0
    candidates.append(round(lowest, 2))
    history = []
    for candidate in candidates:
        measure = measure_box(paragraphs, candidate, width_emu, height_emu, font_path)
        history.append(dict(measure, size_pt=candidate))
        if measure["fits"] and candidate >= minimum - 1e-6:
            return {"size_pt": candidate, "requested_pt": start, "minimum_pt": minimum,
                    "shrink_pt": round(start - candidate, 2), "fits": True,
                    "history": history, **measure}
    final = candidates[-1]
    return {"size_pt": final, "requested_pt": start, "minimum_pt": minimum,
            "shrink_pt": round(start - final, 2), "fits": False,
            "history": history, **measure_box(paragraphs, final, width_emu, height_emu, font_path)}


def image_dimensions(path: Path) -> tuple[int, int]:
    """Read PNG/JPEG dimensions with stdlib; optional Pillow handles more formats."""
    with path.open("rb") as handle:
        header = handle.read(32)
        if header.startswith(b"\x89PNG\r\n\x1a\n") and len(header) >= 24:
            width, height = struct.unpack(">II", header[16:24])
            return width, height
        if header.startswith(b"\xff\xd8"):
            handle.seek(2)
            while True:
                marker_start = handle.read(1)
                if not marker_start:
                    break
                if marker_start != b"\xff":
                    continue
                marker = handle.read(1)
                while marker == b"\xff":
                    marker = handle.read(1)
                if marker in (b"\xd8", b"\xd9"):
                    continue
                length_bytes = handle.read(2)
                if len(length_bytes) != 2:
                    break
                length = struct.unpack(">H", length_bytes)[0]
                if marker and marker[0] in set(range(0xC0, 0xC4)) | set(range(0xC5, 0xC8)) | set(range(0xC9, 0xCC)) | set(range(0xCD, 0xD0)):
                    payload = handle.read(5)
                    if len(payload) == 5:
                        height, width = struct.unpack(">HH", payload[1:5])
                        return width, height
                handle.seek(length - 2, os.SEEK_CUR)
    if Image is not None:
        with Image.open(path) as image:
            return image.size
    raise ValueError(f"unsupported or corrupt image: {path}")


def contain_box(image_width: int, image_height: int, box_width_emu: int, box_height_emu: int) -> dict[str, Any]:
    if min(image_width, image_height, box_width_emu, box_height_emu) <= 0:
        raise ValueError("image and container dimensions must be positive")
    scale = min(box_width_emu / image_width, box_height_emu / image_height)
    width = int(round(image_width * scale))
    height = int(round(image_height * scale))
    return {
        "width_emu": width, "height_emu": height,
        "x_offset_emu": int(round((box_width_emu - width) / 2)),
        "y_offset_emu": int(round((box_height_emu - height) / 2)),
        "scale": scale, "source_ratio": image_width / image_height,
        "placed_ratio": width / height,
    }


def _png_fallback_stats(data: bytes) -> dict[str, Any]:
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("invalid PNG signature")
    pos = 8
    idat = bytearray()
    width = height = bit_depth = color_type = interlace = None
    while pos + 12 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]
        payload = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, bit_depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", payload)
        elif kind == b"IDAT":
            idat.extend(payload)
        elif kind == b"IEND":
            break
    if not width or not height or not idat:
        raise ValueError("PNG has no image data")
    channels = {0: 1, 2: 3, 4: 2, 6: 4}.get(color_type)
    if bit_depth != 8 or channels is None or interlace != 0:
        return {"width": width, "height": height, "decoded": False, "nonblank": len(idat) > 100}
    raw = zlib.decompress(bytes(idat))
    stride = width * channels
    prior = bytearray(stride)
    colors = set()
    offset = 0
    nonwhite = 0
    samples = 0
    for y in range(height):
        filter_type = raw[offset]
        offset += 1
        row = bytearray(raw[offset:offset + stride])
        offset += stride
        bpp = channels
        for x in range(stride):
            left = row[x - bpp] if x >= bpp else 0
            up = prior[x]
            upper_left = prior[x - bpp] if x >= bpp else 0
            if filter_type == 1:
                row[x] = (row[x] + left) & 255
            elif filter_type == 2:
                row[x] = (row[x] + up) & 255
            elif filter_type == 3:
                row[x] = (row[x] + ((left + up) // 2)) & 255
            elif filter_type == 4:
                p = left + up - upper_left
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - upper_left)
                predictor = left if pa <= pb and pa <= pc else up if pb <= pc else upper_left
                row[x] = (row[x] + predictor) & 255
            elif filter_type != 0:
                raise ValueError(f"unsupported PNG filter {filter_type}")
        for x in range(0, width, max(1, width // 64)):
            pixel = tuple(row[x * channels:x * channels + min(3, channels)])
            colors.add(pixel)
            if any(c < 245 for c in pixel[:3]):
                nonwhite += 1
            samples += 1
        prior = row
    return {"width": width, "height": height, "decoded": True,
            "sampled_colors": len(colors), "nonwhite_samples": nonwhite,
            "nonblank": len(colors) > 1 and nonwhite > 0}


def inspect_png(path: Path) -> dict[str, Any]:
    data = path.read_bytes()
    result = {"file": path.name, "bytes": len(data)}
    if Image is not None:
        try:
            with Image.open(path) as image:
                image.load()
                result.update({"width": image.width, "height": image.height, "decoded": True})
                sample = image.convert("RGB")
                sample.thumbnail((160, 160))
                colors = sample.getcolors(maxcolors=26000) or []
                nonwhite = sum(count for count, color in colors if min(color) < 245)
                result.update({"sampled_colors": len(colors), "nonwhite_samples": nonwhite,
                               "nonblank": len(colors) > 1 and nonwhite > 0})
                return result
        except Exception:
            # If optional Pillow cannot decode a valid unusual PNG, use stdlib.
            pass
    result.update(_png_fallback_stats(data))
    return result
