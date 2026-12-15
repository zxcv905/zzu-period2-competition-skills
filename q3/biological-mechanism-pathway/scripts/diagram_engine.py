#!/usr/bin/env python3
"""Deterministic, source-bound, editable SVG diagram geometry and validation.

This module deliberately does not extract scientific entities, infer relations,
calculate statistics, or decide whether a scientific claim is true.  The case
Agent supplies those judgments and their evidence in graph.json.  The checks here
are structural, geometric, provenance, domain-schema, and export checks only.
"""
from __future__ import annotations

import copy
import csv
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

from visual_encodings import prepare_visual_spec

SCHEMA_VERSION = "source-constrained-graph/2.0"
RELATIONS: dict[str, dict[str, Any]] = {
    "activation": {"stroke": "#2166ac", "width": 2.4, "dash": None, "marker": "arrow"},
    "inhibition": {"stroke": "#b2182b", "width": 2.4, "dash": None, "marker": "inhibition"},
    "bind": {"stroke": "#7b3294", "width": 2.5, "dash": None, "marker": "bind"},
    "modify": {"stroke": "#008837", "width": 2.3, "dash": "7 3 2 3", "marker": "arrow"},
    "transport": {"stroke": "#008c95", "width": 3.2, "dash": "10 5", "marker": "open_arrow"},
    "flow": {"stroke": "#d95f02", "width": 3.0, "dash": None, "marker": "arrow"},
    "sequence": {"stroke": "#404040", "width": 2.3, "dash": "4 3", "marker": "open_arrow"},
    "association": {"stroke": "#666666", "width": 2.0, "dash": "2 4", "marker": "square"},
    "feedback": {"stroke": "#c51b7d", "width": 2.5, "dash": "12 4 2 4", "marker": "arrow"},
}
DIRECTED_KINDS = {"activation", "inhibition", "modify", "transport", "flow", "sequence", "feedback"}
UNDIRECTED_KINDS = {"bind", "association"}
SHAPES = {"rectangle", "rounded", "ellipse", "diamond"}
ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.:-]*$")
EPS = 1.0e-6


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def make_issue(code: str, message: str, element_id: str | None = None,
               severity: str = "fail", **detail: Any) -> dict[str, Any]:
    item: dict[str, Any] = {"code": code, "severity": severity, "message": message}
    if element_id is not None:
        item["element_id"] = element_id
    if detail:
        item["detail"] = detail
    return item


def fnum(value: float) -> str:
    if abs(value) < 0.0000005:
        value = 0.0
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return text if text not in ("", "-0") else "0"


def number(value: Any, default: float = 0.0) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else default


def bbox(item: dict[str, Any]) -> tuple[float, float, float, float]:
    return (number(item.get("x")), number(item.get("y")),
            number(item.get("width", item.get("w"))),
            number(item.get("height", item.get("h"))))


def point(item: dict[str, Any]) -> tuple[float, float]:
    return number(item.get("x")), number(item.get("y"))


def center(node: dict[str, Any]) -> tuple[float, float]:
    x, y, w, h = bbox(node)
    return x + w / 2.0, y + h / 2.0


def distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def close_point(a: tuple[float, float], b: tuple[float, float], tol: float = 1e-4) -> bool:
    return distance(a, b) <= tol


def has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u3400-\u9fff\uf900-\ufaff]", text))


class TextMeter:
    """Real font metrics when Pillow can open the discovered font, honest estimate otherwise."""
    def __init__(self, font_path: str | None):
        self.font_path = font_path
        self.method = "Pillow FreeType getlength" if font_path else "Unicode-width estimate"
        self._fonts: dict[int, Any] = {}
        if font_path:
            try:
                from PIL import ImageFont  # type: ignore
                probe = ImageFont.truetype(font_path, 16)
                probe.getlength("probe")
                self._loader = ImageFont.truetype
            except Exception:
                self.font_path = None
                self.method = "Unicode-width estimate (Pillow/font load unavailable)"
                self._loader = None
        else:
            self._loader = None

    def _font(self, size: int) -> Any:
        if not self._loader:
            return None
        if size not in self._fonts:
            try:
                self._fonts[size] = self._loader(self.font_path, size)
            except Exception:
                return None
        return self._fonts[size]

    def width(self, text: str, size: int) -> float:
        font = self._font(size)
        if font is not None:
            try:
                return float(font.getlength(text))
            except Exception:
                pass
        total = 0.0
        for char in text:
            if has_cjk(char) or unicodedewidth(char):
                total += size
            elif char.isspace():
                total += size * 0.34
            elif char in "iljItf.,:;'|!":
                total += size * 0.30
            elif char in "MW@#%":
                total += size * 0.90
            else:
                total += size * 0.57
        return total


def unicodedewidth(char: str) -> bool:
    import unicodedata
    return unicodedata.east_asian_width(char) in ("W", "F")


def shape_contains(node: dict[str, Any], p: tuple[float, float], inflation: float = 0.0) -> bool:
    x, y, w, h = bbox(node)
    if w <= 0 or h <= 0:
        return False
    cx, cy = center(node)
    dx, dy = p[0] - cx, p[1] - cy
    rx, ry = w / 2.0 + inflation, h / 2.0 + inflation
    shape = node.get("shape", "rectangle")
    if shape in ("rectangle", "rounded"):
        if abs(dx) > rx + EPS or abs(dy) > ry + EPS:
            return False
        if shape == "rectangle":
            return True
        radius = min(number(node.get("radius"), min(w, h) * 0.16), w / 2.0, h / 2.0)
        radius = max(0.0, radius)
        if abs(dx) <= rx - radius or abs(dy) <= ry - radius:
            return True
        qx = abs(dx) - (rx - radius)
        qy = abs(dy) - (ry - radius)
        return qx * qx + qy * qy <= (radius + inflation) ** 2 + EPS
    if shape == "ellipse":
        return (dx / rx) ** 2 + (dy / ry) ** 2 <= 1.0 + EPS
    if shape == "diamond":
        return abs(dx) / rx + abs(dy) / ry <= 1.0 + EPS
    return False


def boundary_error(node: dict[str, Any], p: tuple[float, float]) -> float:
    """Approximate Euclidean distance to boundary; zero means on the modeled boundary."""
    x, y, w, h = bbox(node)
    cx, cy = center(node)
    dx, dy = abs(p[0] - cx), abs(p[1] - cy)
    shape = node.get("shape", "rectangle")
    if shape == "rectangle":
        return min(abs(p[0] - x), abs(p[0] - (x + w)), abs(p[1] - y), abs(p[1] - (y + h)))
    if shape == "ellipse":
        value = (dx / (w / 2)) ** 2 + (dy / (h / 2)) ** 2
        return abs(math.sqrt(max(value, 0.0)) - 1.0) * min(w, h) / 2.0
    if shape == "diamond":
        value = dx / (w / 2) + dy / (h / 2)
        return abs(value - 1.0) * min(w, h) / 2.0
    # Exact signed-distance function for a rounded rectangle (straight sides and arcs).
    radius = max(0.0, min(number(node.get("radius"), min(w, h) * 0.16), w / 2.0, h / 2.0))
    qx = dx - (w / 2.0 - radius)
    qy = dy - (h / 2.0 - radius)
    signed_distance = math.hypot(max(qx, 0.0), max(qy, 0.0)) + min(max(qx, qy), 0.0) - radius
    return abs(signed_distance)


def ray_boundary(node: dict[str, Any], toward: tuple[float, float]) -> tuple[float, float]:
    """First exact (to binary-search tolerance) boundary intersection from center."""
    c = center(node)
    dx, dy = toward[0] - c[0], toward[1] - c[1]
    length = math.hypot(dx, dy)
    _, _, w, h = bbox(node)
    if length <= EPS:
        # Degenerate routes are reported separately; choose a real boundary, never center.
        return c[0] + w / 2.0, c[1]
    ux, uy = dx / length, dy / length
    far = max(w, h, length) * 2.0 + 10.0
    outside = (c[0] + ux * far, c[1] + uy * far)
    while not shape_contains(node, outside) and far < 1e7:
        far *= 2
        outside = (c[0] + ux * far, c[1] + uy * far)
    low, high = 0.0, far
    for _ in range(64):
        mid = (low + high) / 2.0
        candidate = (c[0] + ux * mid, c[1] + uy * mid)
        if shape_contains(node, candidate):
            low = mid
        else:
            high = mid
    value = (low + high) / 2.0
    return c[0] + ux * value, c[1] + uy * value


def interface_point(node: dict[str, Any], interface_id: str | None) -> tuple[float, float] | None:
    if not interface_id:
        return None
    for interface in node.get("interfaces", []):
        if isinstance(interface, dict) and interface.get("id") == interface_id:
            x, y, w, h = bbox(node)
            offset = number(interface.get("offset"), 0.5)
            side = interface.get("side")
            if side == "left":
                return x, y + h * offset
            if side == "right":
                return x + w, y + h * offset
            if side == "top":
                return x + w * offset, y
            if side == "bottom":
                return x + w * offset, y + h
    return None


def dedupe_points(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    result: list[tuple[float, float]] = []
    for value in points:
        if not result or not close_point(result[-1], value):
            result.append(value)
    return result


def route_edge(edge: dict[str, Any], src: dict[str, Any], dst: dict[str, Any]) -> dict[str, Any]:
    """Return real polyline coordinates, trimmed to both shape boundaries/interfaces."""
    route = edge.get("route", "straight")
    sc, tc = center(src), center(dst)
    interior: list[tuple[float, float]] = []
    if route == "orthogonal":
        orientation = edge.get("orientation", "horizontal")
        if orientation == "vertical":
            mid_y = number(edge.get("mid"), (sc[1] + tc[1]) / 2.0)
            interior = [(sc[0], mid_y), (tc[0], mid_y)]
        else:
            mid_x = number(edge.get("mid"), (sc[0] + tc[0]) / 2.0)
            interior = [(mid_x, sc[1]), (mid_x, tc[1])]
    elif route == "explicit":
        for waypoint in edge.get("waypoints", []):
            if isinstance(waypoint, dict):
                interior.append(point(waypoint))
            elif isinstance(waypoint, (list, tuple)) and len(waypoint) == 2:
                interior.append((number(waypoint[0]), number(waypoint[1])))
    anchors = dedupe_points([sc, *interior, tc])
    if len(anchors) < 2:
        anchors = [sc, tc]
    src_toward = next((value for value in anchors[1:] if not close_point(value, sc)), tc)
    dst_toward = next((value for value in reversed(anchors[:-1]) if not close_point(value, tc)), sc)
    start = interface_point(src, edge.get("src_interface")) or ray_boundary(src, src_toward)
    end = interface_point(dst, edge.get("dst_interface")) or ray_boundary(dst, dst_toward)
    points = dedupe_points([start, *interior, end])
    if len(points) < 2:
        points = [start, end]
    d = "M " + " L ".join(f"{fnum(x)} {fnum(y)}" for x, y in points)
    return {
        "points": [[x, y] for x, y in points], "d": d,
        "start": [start[0], start[1]], "end": [end[0], end[1]],
        "start_boundary_error": boundary_error(src, start),
        "end_boundary_error": boundary_error(dst, end),
        "route": route, "src": src.get("id"), "dst": dst.get("id"),
    }


def path_length_point(points: list[list[float]], fraction: float = 0.5) -> tuple[float, float]:
    pairs = [((a[0], a[1]), (b[0], b[1])) for a, b in zip(points, points[1:])]
    lengths = [distance(a, b) for a, b in pairs]
    total = sum(lengths)
    if total <= EPS:
        return tuple(points[0]) if points else (0.0, 0.0)
    target = total * fraction
    traversed = 0.0
    for (a, b), length in zip(pairs, lengths):
        if traversed + length >= target and length > EPS:
            local = (target - traversed) / length
            return a[0] + (b[0] - a[0]) * local, a[1] + (b[1] - a[1]) * local
        traversed += length
    return tuple(points[-1])


def orientation(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def on_segment(a: tuple[float, float], b: tuple[float, float], p: tuple[float, float]) -> bool:
    return (min(a[0], b[0]) - EPS <= p[0] <= max(a[0], b[0]) + EPS and
            min(a[1], b[1]) - EPS <= p[1] <= max(a[1], b[1]) + EPS and
            abs(orientation(a, b, p)) <= 1e-5)


def segment_intersection(a: tuple[float, float], b: tuple[float, float],
                         c: tuple[float, float], d: tuple[float, float]) -> tuple[str, tuple[float, float] | None]:
    o1, o2, o3, o4 = orientation(a, b, c), orientation(a, b, d), orientation(c, d, a), orientation(c, d, b)
    if ((o1 > EPS and o2 < -EPS) or (o1 < -EPS and o2 > EPS)) and ((o3 > EPS and o4 < -EPS) or (o3 < -EPS and o4 > EPS)):
        denominator = (a[0] - b[0]) * (c[1] - d[1]) - (a[1] - b[1]) * (c[0] - d[0])
        if abs(denominator) <= EPS:
            return "cross", None
        px = ((a[0] * b[1] - a[1] * b[0]) * (c[0] - d[0]) - (a[0] - b[0]) * (c[0] * d[1] - c[1] * d[0])) / denominator
        py = ((a[0] * b[1] - a[1] * b[0]) * (c[1] - d[1]) - (a[1] - b[1]) * (c[0] * d[1] - c[1] * d[0])) / denominator
        return "cross", (px, py)
    if abs(o1) <= EPS and abs(o2) <= EPS and abs(o3) <= EPS and abs(o4) <= EPS:
        overlap_x = max(0.0, min(max(a[0], b[0]), max(c[0], d[0])) - max(min(a[0], b[0]), min(c[0], d[0])))
        overlap_y = max(0.0, min(max(a[1], b[1]), max(c[1], d[1])) - max(min(a[1], b[1]), min(c[1], d[1])))
        if overlap_x > EPS or overlap_y > EPS:
            return "overlap", None
    for p, q, r in ((c, a, b), (d, a, b), (a, c, d), (b, c, d)):
        if on_segment(q, r, p):
            return "touch", p
    return "none", None


def shape_polygon(node: dict[str, Any]) -> list[tuple[float, float]]:
    x, y, w, h = bbox(node)
    shape = node.get("shape", "rectangle")
    if shape == "diamond":
        return [(x + w / 2, y), (x + w, y + h / 2), (x + w / 2, y + h), (x, y + h / 2)]
    if shape == "ellipse":
        return [(x + w / 2 + w / 2 * math.cos(2 * math.pi * i / 96),
                 y + h / 2 + h / 2 * math.sin(2 * math.pi * i / 96)) for i in range(96)]
    if shape == "rounded":
        radius = max(0.0, min(number(node.get("radius"), min(w, h) * 0.16), w / 2, h / 2))
        points: list[tuple[float, float]] = []
        for cx, cy, start in ((x + w - radius, y + radius, -90), (x + w - radius, y + h - radius, 0),
                              (x + radius, y + h - radius, 90), (x + radius, y + radius, 180)):
            for j in range(10):
                angle = math.radians(start + j * 90 / 9)
                points.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
        return points
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


def segment_hits_node(a: tuple[float, float], b: tuple[float, float], node: dict[str, Any]) -> bool:
    # Bounding-box rejection first, then analytic containment/polygon boundaries.
    x, y, w, h = bbox(node)
    if max(a[0], b[0]) < x or min(a[0], b[0]) > x + w or max(a[1], b[1]) < y or min(a[1], b[1]) > y + h:
        return False
    if shape_contains(node, a, -0.001) or shape_contains(node, b, -0.001) or shape_contains(node, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), -0.001):
        return True
    polygon = shape_polygon(node)
    for c, d in zip(polygon, polygon[1:] + polygon[:1]):
        kind, _ = segment_intersection(a, b, c, d)
        if kind != "none":
            return True
    return False


def boxes_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return min(ax + aw, bx + bw) - max(ax, bx) > 0.01 and min(ay + ah, by + bh) - max(ay, by) > 0.01


def box_inside(inner: tuple[float, float, float, float], outer: tuple[float, float, float, float], tol: float = 0.01) -> bool:
    ix, iy, iw, ih = inner
    ox, oy, ow, oh = outer
    return ix >= ox - tol and iy >= oy - tol and ix + iw <= ox + ow + tol and iy + ih <= oy + oh + tol


def normalized_space(text: str) -> str:
    return " ".join(text.split())


class SourceVerifier:
    def __init__(self, spec: dict[str, Any], case_dir: Path, spec_path: Path):
        self.case_dir = case_dir
        self.spec_dir = spec_path.parent
        self.issues: list[dict[str, Any]] = []
        self.records: list[dict[str, Any]] = []
        self.registry: dict[str, dict[str, Any]] = {}
        self.cache: dict[str, dict[str, Any]] = {}
        raw_sources = spec.get("sources", [])
        if not isinstance(raw_sources, list):
            self.issues.append(make_issue("sources_type", "spec.sources must be an array"))
            raw_sources = []
        for index, source in enumerate(raw_sources):
            if not isinstance(source, dict) or not isinstance(source.get("id"), str):
                self.issues.append(make_issue("source_id", f"sources[{index}] needs a stable string id"))
                continue
            source_id = source["id"]
            if source_id in self.registry:
                self.issues.append(make_issue("duplicate_id", f"duplicate source id {source_id!r}", source_id))
                continue
            self.registry[source_id] = source
            self.records.append(self._register(source))

    def _resolve(self, raw_path: str) -> Path:
        path = Path(raw_path).expanduser()
        if path.is_absolute():
            return path
        candidate = (self.case_dir / path).resolve()
        if candidate.exists():
            return candidate
        return (self.spec_dir / path).resolve()

    def _register(self, source: dict[str, Any]) -> dict[str, Any]:
        source_id = source["id"]
        raw_path = source.get("path")
        record = copy.deepcopy(source)
        record.update({"source_id": source_id, "declared_sha256": source.get("sha256"),
                       "actual_sha256": None, "readable": False})
        if not isinstance(raw_path, str) or not raw_path:
            self.issues.append(make_issue("source_path", f"source {source_id!r} has no path", source_id))
            return record
        resolved = self._resolve(raw_path)
        record["resolved_path"] = str(resolved)
        if not resolved.is_file():
            self.issues.append(make_issue("source_unreadable", f"source file does not exist: {raw_path}", source_id))
            return record
        try:
            actual = sha256_file(resolved)
            record.update({"actual_sha256": actual, "bytes": resolved.stat().st_size, "readable": True})
            declared = source.get("sha256")
            if not isinstance(declared, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", declared):
                self.issues.append(make_issue("source_hash", f"source {source_id!r} needs a declared SHA-256", source_id))
            elif declared.lower() != actual:
                self.issues.append(make_issue("source_hash_mismatch", f"source {source_id!r} SHA-256 does not match the actual file", source_id,
                                              declared=declared, actual=actual))
        except Exception as exc:
            self.issues.append(make_issue("source_unreadable", f"cannot hash {raw_path}: {exc}", source_id))
        return record

    def _text(self, source_id: str, record: dict[str, Any], page: int | None) -> tuple[str | None, str | None]:
        key = f"{source_id}:{page}"
        if key in self.cache:
            cached = self.cache[key]
            return cached.get("text"), cached.get("error")
        path = Path(record.get("resolved_path", ""))
        result: dict[str, Any] = {"text": None, "error": None}
        try:
            if path.suffix.lower() == ".pdf":
                executable = shutil.which("pdftotext")
                if not executable:
                    result["error"] = "pdftotext unavailable; quote location needs review"
                else:
                    command = [executable]
                    if page:
                        command += ["-f", str(page), "-l", str(page)]
                    command += ["-layout", str(path), "-"]
                    process = subprocess.run(command, capture_output=True, text=True, timeout=35)
                    if process.returncode:
                        result["error"] = process.stderr.strip()[-600:] or "pdftotext failed"
                    else:
                        result["text"] = process.stdout
            else:
                result["text"] = path.read_text(encoding="utf-8-sig")
        except Exception as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
        self.cache[key] = result
        return result["text"], result["error"]

    def _pdf_page_count(self, source_id: str, path: Path) -> tuple[int | None, str | None]:
        key = f"pdf-pages:{source_id}"
        if key in self.cache:
            cached = self.cache[key]
            return cached.get("value"), cached.get("error")
        result: dict[str, Any] = {"value": None, "error": None}
        executable = shutil.which("pdfinfo")
        if not executable:
            result["error"] = "pdfinfo unavailable; PDF visual page cannot be certified"
        else:
            try:
                process = subprocess.run([executable, str(path)], capture_output=True, text=True, timeout=25)
                match = re.search(r"^Pages:\s+(\d+)\s*$", process.stdout, re.M)
                if process.returncode == 0 and match:
                    result["value"] = int(match.group(1))
                else:
                    result["error"] = process.stderr.strip()[-600:] or "pdfinfo did not report a page count"
            except Exception as exc:
                result["error"] = f"{type(exc).__name__}: {exc}"
        self.cache[key] = result
        return result["value"], result["error"]

    def _raster_dimensions(self, source_id: str, path: Path, page: int) -> tuple[tuple[int, int, int] | None, str | None]:
        key = f"raster-size:{source_id}:{page}"
        if key in self.cache:
            cached = self.cache[key]
            return cached.get("value"), cached.get("error")
        result: dict[str, Any] = {"value": None, "error": None}
        try:
            from PIL import Image  # type: ignore
            with Image.open(path) as image:
                frame_count = int(getattr(image, "n_frames", 1))
                if 1 <= page <= frame_count:
                    image.seek(page - 1)
                width, height = map(int, image.size)
                result["value"] = (width, height, frame_count)
        except ImportError:
            result["error"] = "Pillow unavailable; raster visual bbox cannot be certified"
        except Exception as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
        self.cache[key] = result
        return result["value"], result["error"]

    def _editable_element_ids(self, source_id: str, path: Path) -> set[str]:
        key = f"editable-ids:{source_id}"
        if key not in self.cache:
            root = ET.parse(path).getroot()
            self.cache[key] = {"value": {element.attrib["id"] for element in root.iter() if element.attrib.get("id")}}
        return set(self.cache[key]["value"])

    def evidence(self, element_id: str, element_type: str, claim: str, locator: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        evidence: dict[str, Any] = {"element_id": element_id, "element_type": element_type,
                                    "claim": claim, "source": copy.deepcopy(locator)}
        issues: list[dict[str, Any]] = []
        if not isinstance(locator, dict):
            issues.append(make_issue("missing_source", "element has no source locator object", element_id))
            evidence["verification"] = {"result": "fail", "detail": "source locator missing or not an object"}
            return evidence, issues
        source_id = locator.get("source_id")
        record = next((item for item in self.registry if item == source_id), None)
        if not isinstance(source_id, str) or source_id not in self.registry:
            issues.append(make_issue("unknown_source_id", f"unknown source_id {source_id!r}", element_id))
            evidence["verification"] = {"result": "fail", "detail": "unknown source_id"}
            return evidence, issues
        registered = next(item for item in self.records if item["source_id"] == source_id)
        evidence.update({"source_path": registered.get("path"), "source_sha256": registered.get("actual_sha256")})
        if not registered.get("readable"):
            issues.append(make_issue("source_unreadable", "element source is not readable", element_id))
            evidence["verification"] = {"result": "fail", "detail": "source file unreadable"}
            return evidence, issues
        kind = locator.get("type")
        path = Path(registered["resolved_path"])
        if kind == "text_quote":
            quote = locator.get("quote")
            page = locator.get("page")
            line = locator.get("line")
            if not isinstance(quote, str) or not quote:
                issues.append(make_issue("source_quote", "text_quote locator needs a non-empty quote", element_id))
                evidence["verification"] = {"result": "fail"}
            elif page is not None and (not isinstance(page, int) or isinstance(page, bool) or page < 1):
                issues.append(make_issue("source_page", "source page must be a positive integer", element_id))
                evidence["verification"] = {"result": "fail"}
            elif line is not None and (not isinstance(line, int) or isinstance(line, bool) or line < 1):
                issues.append(make_issue("source_line", "plain-text source line must be a positive integer", element_id))
                evidence["verification"] = {"result": "fail"}
            else:
                text, error = self._text(source_id, registered, page)
                if text is None:
                    issues.append(make_issue("source_quote_unverified", error or "quote could not be checked", element_id, "needs_review"))
                    evidence["verification"] = {"result": "needs_review", "detail": error}
                elif quote in text:
                    match_index = text.index(quote)
                    if path.suffix.lower() != ".pdf" and line is not None and "\n" not in quote:
                        lines = text.splitlines(keepends=True)
                        if line <= len(lines):
                            local_index = lines[line - 1].find(quote)
                            if local_index >= 0:
                                match_index = sum(len(value) for value in lines[:line - 1]) + local_index
                    actual_line = text[:match_index].count("\n") + 1
                    actual_end_line = actual_line + quote.count("\n")
                    if path.suffix.lower() != ".pdf" and line is not None and line != actual_line:
                        issues.append(make_issue("source_line_mismatch", f"quote begins at plain-text line {actual_line}, not declared line {line}", element_id,
                                                 actual_line=actual_line, declared_line=line))
                        evidence["verification"] = {"result": "fail", "match": "exact_text_wrong_line", "line": actual_line, "end_line": actual_end_line}
                    else:
                        evidence["verification"] = {"result": "pass", "match": "exact", "line": actual_line, "end_line": actual_end_line}
                elif path.suffix.lower() == ".pdf" and normalized_space(quote) in normalized_space(text):
                    evidence["verification"] = {"result": "pass", "match": "PDF whitespace-normalized; quote preserved verbatim in evidence", "page": page}
                else:
                    issues.append(make_issue("source_quote_mismatch", "quote does not occur in the located source text/page", element_id))
                    evidence["verification"] = {"result": "fail", "match": "not_found"}
        elif kind == "table_cell":
            row, column, value = locator.get("row"), locator.get("column"), locator.get("value")
            if not isinstance(row, int) or isinstance(row, bool) or row < 1 or not isinstance(column, str) or not isinstance(value, str):
                issues.append(make_issue("source_cell", "table_cell needs row>=1, exact column and verbatim string value", element_id))
                evidence["verification"] = {"result": "fail"}
            else:
                try:
                    with path.open("r", encoding="utf-8-sig", newline="") as handle:
                        rows = list(csv.DictReader(handle))
                    actual = rows[row - 1].get(column) if row <= len(rows) else None
                    if actual == value:
                        evidence["verification"] = {"result": "pass", "match": "exact table cell", "row": row, "column": column}
                    else:
                        issues.append(make_issue("source_cell_mismatch", "table cell value/column/row does not match source", element_id,
                                                 expected=value, actual=actual))
                        evidence["verification"] = {"result": "fail", "actual": actual}
                except Exception as exc:
                    issues.append(make_issue("source_cell_unverified", f"table could not be checked: {exc}", element_id))
                    evidence["verification"] = {"result": "fail"}
        elif kind == "visual_region":
            page, region = locator.get("page"), locator.get("bbox")
            valid_box = isinstance(region, (list, tuple)) and len(region) == 4 and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in region) and region[0] >= 0 and region[1] >= 0 and region[2] > 0 and region[3] > 0
            if not isinstance(page, int) or isinstance(page, bool) or page < 1 or not valid_box:
                issues.append(make_issue("source_visual_region", "visual_region needs positive page and nonnegative [x,y,width,height] with positive size", element_id))
                evidence["verification"] = {"result": "fail"}
            elif path.suffix.lower() == ".pdf":
                page_count, error = self._pdf_page_count(source_id, path)
                if error:
                    issues.append(make_issue("source_visual_page_unverified", error, element_id, "needs_review"))
                    evidence["verification"] = {"result": "needs_review", "detail": error}
                elif page_count is not None and page > page_count:
                    issues.append(make_issue("source_visual_page_missing", f"visual source page {page} exceeds actual PDF page count {page_count}", element_id, actual_pages=page_count))
                    evidence["verification"] = {"result": "fail", "actual_pages": page_count}
                else:
                    evidence["verification"] = {"result": "pass", "actual_pages": page_count, "scope": "source identity and existing PDF page; scientific region interpretation remains with case Agent"}
            elif path.suffix.lower() in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp"):
                dimensions, error = self._raster_dimensions(source_id, path, page)
                if error:
                    issues.append(make_issue("source_visual_bbox_unverified", error, element_id, "needs_review"))
                    evidence["verification"] = {"result": "needs_review", "detail": error}
                elif dimensions and page > dimensions[2]:
                    issues.append(make_issue("source_visual_page_missing", f"visual source page/frame {page} exceeds actual raster frame count {dimensions[2]}", element_id, actual_frames=dimensions[2]))
                    evidence["verification"] = {"result": "fail", "actual_pages": dimensions[2], "actual_dimensions": dimensions[:2]}
                elif dimensions and (region[0] + region[2] > dimensions[0] + 0.01 or region[1] + region[3] > dimensions[1] + 0.01):
                    issues.append(make_issue("source_visual_bbox_missing", f"visual bbox {list(region)} exceeds actual raster size {dimensions[:2]}", element_id, actual_dimensions=dimensions[:2]))
                    evidence["verification"] = {"result": "fail", "actual_dimensions": dimensions[:2]}
                else:
                    evidence["verification"] = {"result": "pass", "actual_pages": dimensions[2] if dimensions else None, "actual_dimensions": dimensions[:2] if dimensions else None, "scope": "source identity and existing raster region/frame; scientific region interpretation remains with case Agent"}
            else:
                issues.append(make_issue("source_visual_type", "visual_region requires a real PDF or raster image source", element_id))
                evidence["verification"] = {"result": "fail"}
        elif kind == "editable_source":
            original_id = locator.get("element_id")
            if not isinstance(original_id, str) or not original_id:
                issues.append(make_issue("source_editable_id", "editable_source locator needs the original element_id", element_id))
                evidence["verification"] = {"result": "fail"}
            else:
                try:
                    available_ids = self._editable_element_ids(source_id, path)
                    if original_id not in available_ids:
                        raise KeyError(original_id)
                    evidence["verification"] = {"result": "pass", "match": "exact original XML element id", "scope": "editable source identity and element id"}
                except KeyError:
                    issues.append(make_issue("source_editable_id_missing", f"element_id {original_id!r} does not exist in the actual editable source", element_id))
                    evidence["verification"] = {"result": "fail", "match": "id_not_found"}
                except Exception as exc:
                    issues.append(make_issue("source_editable_unreadable", f"editable source XML could not be parsed: {type(exc).__name__}: {exc}", element_id))
                    evidence["verification"] = {"result": "fail", "detail": str(exc)}
        else:
            issues.append(make_issue("source_locator_type", "source.type must be text_quote, table_cell, visual_region or editable_source", element_id))
            evidence["verification"] = {"result": "fail"}
        declared_hash = registered.get("declared_sha256")
        if not isinstance(declared_hash, str) or declared_hash.lower() != registered.get("actual_sha256"):
            issues.append(make_issue("source_hash_mismatch", "element source hash is not verified", element_id))
        return evidence, issues


def _elements(spec: dict[str, Any], key: str, issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    value = spec.get(key, [])
    if not isinstance(value, list):
        issues.append(make_issue("collection_type", f"spec.{key} must be an array"))
        return []
    return [item if isinstance(item, dict) else {} for item in value]


def analyze_spec(spec: dict[str, Any], config: dict[str, Any], case_dir: Path,
                 spec_path: Path, font: dict[str, Any]) -> dict[str, Any]:
    """Validate and lay out one Agent-authored graph without inventing content."""
    issues: list[dict[str, Any]] = []
    geometry: dict[str, Any] = {"edges": {}, "text_boxes": [], "legend": None}
    meter = TextMeter(font.get("path"))
    if not isinstance(spec, dict):
        return {"issues": [make_issue("spec_type", "graph spec root must be an object")], "geometry": geometry,
                "evidence": [], "sources": [], "domain_checks": [], "text_metric_method": meter.method}
    spec, legend_entries, visual_issues = prepare_visual_spec(spec)
    issues.extend(visual_issues)
    if spec.get("schema_version") != SCHEMA_VERSION:
        issues.append(make_issue("schema_version", f"schema_version must be {SCHEMA_VERSION!r}"))
    expected_domain = config.get("domain")
    if spec.get("domain") != expected_domain:
        issues.append(make_issue("domain_mismatch", f"spec.domain must be {expected_domain!r} for this Skill"))
    canvas = spec.get("canvas")
    if not isinstance(canvas, dict):
        issues.append(make_issue("canvas_missing", "canvas object with positive width/height is required", "canvas"))
        canvas = {"width": 1200, "height": 800}
    canvas_w, canvas_h = number(canvas.get("width")), number(canvas.get("height"))
    if not (100 <= canvas_w <= 10000 and 100 <= canvas_h <= 10000):
        issues.append(make_issue("canvas_size", "canvas width and height must be 100..10000", "canvas"))
    regions = _elements(spec, "regions", issues)
    nodes = _elements(spec, "nodes", issues)
    edges = _elements(spec, "edges", issues)
    annotations = _elements(spec, "annotations", issues)
    seen: dict[str, str] = {}
    registry: dict[str, dict[str, Any]] = {}
    element_sources: list[tuple[str, str, str, Any]] = []
    data_value_expectations: dict[str, tuple[float, Any]] = {}

    def register(item: dict[str, Any], kind: str, index: int, claim: str | None = None) -> str:
        raw_id = item.get("id")
        element_id = raw_id if isinstance(raw_id, str) else f"<missing:{kind}:{index}>"
        if not isinstance(raw_id, str) or not ID_RE.fullmatch(raw_id):
            issues.append(make_issue("invalid_id", f"{kind}[{index}] needs stable XML-safe id matching {ID_RE.pattern}", element_id))
        elif raw_id in seen:
            issues.append(make_issue("duplicate_id", f"duplicate id {raw_id!r}; first used by {seen[raw_id]}", raw_id,
                                     first_element=seen[raw_id], duplicate_element=kind))
        else:
            seen[raw_id] = f"{kind}[{index}]"
            registry[raw_id] = item
        actual_claim = claim if claim is not None else str(item.get("label", item.get("text", raw_id)))
        element_sources.append((element_id, kind, actual_claim, item.get("source")))
        return element_id

    for index, region in enumerate(regions):
        register(region, "region", index, str(region.get("label", "")))
    for index, node in enumerate(nodes):
        register(node, "node", index, str(node.get("label", "")))
        value_sources = node.get("value_sources", {})
        values = node.get("values", {})
        if isinstance(value_sources, dict):
            for field, locator in value_sources.items():
                value = values.get(field) if isinstance(values, dict) else None
                evidence_id = f"{node.get('id')}:value:{field}"
                element_sources.append((evidence_id, "data_value", f"{node.get('label')} {field}={value}", locator))
                if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                    data_value_expectations[evidence_id] = (float(value), locator)
        for port_index, interface in enumerate(node.get("interfaces", []) if isinstance(node.get("interfaces", []), list) else []):
            if isinstance(interface, dict):
                register(interface, "interface", port_index, f"interface {interface.get('id')} of {node.get('id')}")
    for index, edge in enumerate(edges):
        register(edge, "edge", index, f"{edge.get('src')} {edge.get('kind')} {edge.get('dst')} {edge.get('label', edge.get('modification', ''))}".strip())
        value_sources = edge.get("value_sources", {})
        values = edge.get("values", {})
        if isinstance(value_sources, dict):
            for field, locator in value_sources.items():
                value = values.get(field) if isinstance(values, dict) else None
                evidence_id = f"{edge.get('id')}:value:{field}"
                element_sources.append((evidence_id, "data_value", f"{edge.get('id')} {field}={value}", locator))
                if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                    data_value_expectations[evidence_id] = (float(value), locator)
    for index, annotation in enumerate(annotations):
        register(annotation, "annotation", index, str(annotation.get("text", "")))
    title = spec.get("title")
    if not isinstance(title, dict):
        issues.append(make_issue("title_missing", "title must be an object with id, text and source", "title"))
        title = {"id": "title", "text": ""}
        element_sources.append(("title", "title", "", None))
    else:
        register(title, "title", 0, str(title.get("text", "")))
    legend = spec.get("legend")
    legend_items: list[dict[str, Any]] = legend_entries
    if legend is not None:
        if not isinstance(legend, dict):
            issues.append(make_issue("legend_type", "legend must be an object", "legend"))
            legend = None
        else:
            register(legend, "legend", 0, str(legend.get("title", "Legend")))
    elif nodes or edges:
        issues.append(make_issue("legend_missing", "a source-bound legend canvas is required when graph elements are used", "legend"))
    encodings = spec.get("encodings", [])
    for index, encoding in enumerate(encodings if isinstance(encodings, list) else []):
        register(encoding, "encoding", index, str(encoding.get("label", "")))
    source_verifier = SourceVerifier(spec, case_dir, spec_path)
    issues.extend(source_verifier.issues)
    evidence: list[dict[str, Any]] = []
    for element_id, kind, claim, locator in element_sources:
        record, source_issues = source_verifier.evidence(element_id, kind, claim, locator)
        evidence.append(record)
        issues.extend(source_issues)
    for record in evidence:
        element_id = record.get("element_id")
        if element_id not in data_value_expectations or record.get("verification", {}).get("result") != "pass":
            continue
        expected, locator = data_value_expectations[element_id]
        raw = locator.get("quote") if isinstance(locator, dict) and locator.get("type") == "text_quote" else locator.get("value") if isinstance(locator, dict) and locator.get("type") == "table_cell" else None
        tokens = re.findall(r"(?<![A-Za-z0-9_.])[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", raw) if isinstance(raw, str) else []
        numeric_match = False
        for token in tokens:
            try:
                if math.isclose(float(token), expected, rel_tol=0.0, abs_tol=1e-12):
                    numeric_match = True
                    break
            except ValueError:
                pass
        if not numeric_match:
            issues.append(make_issue("q3_data_value_evidence", f"numeric value {expected:g} does not occur in its exact data-value source locator", str(element_id), expected=expected, locator_text=raw))
            record["verification"] = {"result": "fail", "detail": "source locator resolved, but its numeric value does not match the encoded value"}
        else:
            record["verification"]["numeric_value_match"] = expected
    source_by_id = {item["source_id"]: item for item in source_verifier.records}
    for record in evidence:
        locator = record.get("source")
        if isinstance(locator, dict):
            sid = locator.get("source_id")
            if sid in source_by_id:
                record["source_sha256"] = source_by_id[sid].get("actual_sha256")

    region_map = {item.get("id"): item for item in regions if isinstance(item.get("id"), str)}
    node_map = {item.get("id"): item for item in nodes if isinstance(item.get("id"), str)}
    for index, region in enumerate(regions):
        x, y, w, h = bbox(region)
        rid = region.get("id") if isinstance(region.get("id"), str) else f"regions[{index}]"
        if w <= 0 or h <= 0:
            issues.append(make_issue("region_size", "region width/height must be positive", rid))
        if not box_inside((x, y, w, h), (0, 0, canvas_w, canvas_h)):
            issues.append(make_issue("canvas_bounds", "region extends outside canvas", rid, box=[x, y, w, h]))
        if not isinstance(region.get("label"), str) or not region.get("label"):
            issues.append(make_issue("region_label", "region needs a source-bound label", rid))
        parent = region.get("parent")
        if parent is not None:
            if parent not in region_map:
                issues.append(make_issue("parent_reference", f"unknown parent region {parent!r}", rid))
            elif not box_inside((x, y, w, h), bbox(region_map[parent])):
                issues.append(make_issue("parent_containment", f"region is not contained by parent {parent!r}", rid,
                                         parent=parent, child_box=[x, y, w, h], parent_box=list(bbox(region_map[parent]))))
    def root_region(region_id: str | None) -> str | None:
        visited: set[str] = set()
        current = region_id
        while current in region_map and current not in visited:
            visited.add(current)
            parent = region_map[current].get("parent")
            if not isinstance(parent, str):
                return current
            current = parent
        return current if current in region_map else region_id
    for region in regions:
        rid = region.get("id")
        if not isinstance(rid, str):
            continue
        visited: set[str] = set()
        current: str | None = rid
        while isinstance(current, str) and current in region_map:
            if current in visited:
                issues.append(make_issue("parent_cycle", "region parent cycle detected", rid, cycle_start=current))
                break
            visited.add(current)
            parent = region_map[current].get("parent")
            current = parent if isinstance(parent, str) else None
    # Sibling regions may nest by parent, but may not accidentally overlap one another.
    for i, first in enumerate(regions):
        for second in regions[i + 1:]:
            if first.get("parent") == second.get("parent") and boxes_overlap(bbox(first), bbox(second)):
                issues.append(make_issue("region_overlap", "sibling regions overlap", str(first.get("id")),
                                         other=str(second.get("id"))))
    for index, node in enumerate(nodes):
        x, y, w, h = bbox(node)
        nid = node.get("id") if isinstance(node.get("id"), str) else f"nodes[{index}]"
        if node.get("shape") not in SHAPES:
            issues.append(make_issue("node_shape", f"shape must be one of {sorted(SHAPES)}", nid))
        if w <= 0 or h <= 0:
            issues.append(make_issue("node_size", "node width/height must be positive", nid))
        if not isinstance(node.get("label"), str) or not node.get("label"):
            issues.append(make_issue("node_label", "node needs a non-empty source-bound label", nid))
        if not isinstance(node.get("category"), str) or not node.get("category"):
            issues.append(make_issue("node_category", "node needs an explicit legend category", nid))
        if not box_inside((x, y, w, h), (0, 0, canvas_w, canvas_h)):
            issues.append(make_issue("canvas_bounds", "node extends outside canvas", nid, box=[x, y, w, h]))
        parent = node.get("parent")
        if parent is not None:
            if parent not in region_map:
                issues.append(make_issue("parent_reference", f"unknown parent region {parent!r}", nid))
            elif node.get("membrane_span") is True:
                px, py, pw, ph = bbox(region_map[parent])
                spans_both = y < py - 0.01 and y + h > py + ph + 0.01
                within_sides = x >= px - 0.01 and x + w <= px + pw + 0.01
                if not spans_both or not within_sides:
                    issues.append(make_issue("membrane_span_geometry", "membrane_span node must cross both membrane boundaries while staying within its lateral limits", nid,
                                             parent=parent, node_box=[x, y, w, h], membrane_box=[px, py, pw, ph]))
            elif not box_inside((x, y, w, h), bbox(region_map[parent])):
                issues.append(make_issue("parent_containment", f"node is not contained by parent {parent!r}", nid,
                                         parent=parent, node_box=[x, y, w, h], parent_box=list(bbox(region_map[parent]))))
        interfaces = node.get("interfaces", [])
        if not isinstance(interfaces, list):
            issues.append(make_issue("interfaces_type", "node.interfaces must be an array", nid))
            interfaces = []
        for interface in interfaces:
            if not isinstance(interface, dict):
                issues.append(make_issue("interface_type", "interface must be an object", nid))
                continue
            iid = interface.get("id")
            if interface.get("side") not in ("left", "right", "top", "bottom"):
                issues.append(make_issue("interface_side", "interface side must be left/right/top/bottom", str(iid)))
            offset = interface.get("offset")
            if not isinstance(offset, (int, float)) or isinstance(offset, bool) or not (0 <= offset <= 1):
                issues.append(make_issue("interface_offset", "interface offset must be numeric in [0,1]", str(iid)))
    for i, first in enumerate(nodes):
        for second in nodes[i + 1:]:
            if boxes_overlap(bbox(first), bbox(second)):
                issues.append(make_issue("node_overlap", f"node overlaps {second.get('id')!r}", str(first.get("id")),
                                         other=str(second.get("id")), first_box=list(bbox(first)), second_box=list(bbox(second))))

    def add_text(element_id: str, kind: str, text: str, box: tuple[float, float, float, float], size: int,
                 padding: float = 0.0, align: str = "center") -> None:
        lines = text.split("\n")
        line_height = size * 1.25
        widths = [meter.width(line, size) for line in lines]
        actual_w = max(widths, default=0.0)
        actual_h = len(lines) * line_height
        x, y, w, h = box
        record = {"element_id": element_id, "kind": kind, "text": text, "lines": lines,
                  "box": list(box), "font_size": size, "line_height": line_height,
                  "measured_width": actual_w, "measured_height": actual_h, "padding": padding, "align": align}
        geometry["text_boxes"].append(record)
        if actual_w + 2 * padding > w + 0.5 or actual_h + 2 * padding > h + 0.5:
            issues.append(make_issue("text_overflow", "text exceeds its approximate measured text box", element_id,
                                     available=[w, h], measured=[actual_w + 2 * padding, actual_h + 2 * padding], lines=lines))
        if not box_inside((x, y, w, h), (0, 0, canvas_w, canvas_h)):
            issues.append(make_issue("canvas_bounds", "text box extends outside canvas", element_id, box=list(box)))
    for region in regions:
        x, y, w, h = bbox(region)
        add_text(str(region.get("id")), "region", str(region.get("label", "")), (x + 12, y + 6, max(0, w - 24), 28), int(number(region.get("font_size"), 17)), align="left")
    for node in nodes:
        x, y, w, h = bbox(node)
        add_text(str(node.get("id")), "node", str(node.get("label", "")), (x + 8, y + 6, max(0, w - 16), max(0, h - 12)), int(number(node.get("font_size"), 16)), padding=2)
    title_text = str(title.get("text", ""))
    if not title_text:
        issues.append(make_issue("title_text", "title.text must be non-empty", str(title.get("id"))))
    title_size = int(number(title.get("font_size"), 25))
    title_box = (number(title.get("x"), 24), number(title.get("y"), 16),
                 number(title.get("width"), max(1, canvas_w - 48)), number(title.get("height"), title_size * 1.45))
    add_text(str(title.get("id")), "title", title_text, title_box, title_size, align=str(title.get("align", "center")))
    for annotation in annotations:
        aid = str(annotation.get("id"))
        x, y, w, h = bbox(annotation)
        if w <= 0 or h <= 0 or not box_inside((x, y, w, h), (0, 0, canvas_w, canvas_h)):
            issues.append(make_issue("canvas_bounds", "annotation has invalid size or extends outside canvas", aid, box=[x, y, w, h]))
        if not isinstance(annotation.get("text"), str) or not annotation.get("text"):
            issues.append(make_issue("annotation_text", "annotation.text must be non-empty", aid))
        parent = annotation.get("parent")
        if parent is not None and (parent not in region_map or not box_inside((x, y, w, h), bbox(region_map.get(parent, {})))):
            issues.append(make_issue("parent_containment", "annotation is not contained by its parent region", aid, parent=parent))
        add_text(aid, "annotation", str(annotation.get("text", "")), bbox(annotation), int(number(annotation.get("font_size"), 14)), padding=3, align=str(annotation.get("align", "left")))

    for index, edge in enumerate(edges):
        eid = str(edge.get("id", f"edges[{index}]"))
        src_id, dst_id, kind = edge.get("src"), edge.get("dst"), edge.get("kind")
        if src_id not in node_map or dst_id not in node_map:
            issues.append(make_issue("dangling_edge", f"edge endpoints must both reference existing nodes: {src_id!r} -> {dst_id!r}", eid,
                                     src=src_id, dst=dst_id))
            continue
        if src_id == dst_id:
            issues.append(make_issue("self_edge", "self edges require an explicit non-degenerate external route; this compact kernel rejects them", eid))
        if kind not in RELATIONS:
            issues.append(make_issue("unknown_relation", f"unknown relation kind {kind!r}; no relation was inferred or substituted", eid,
                                     allowed=sorted(RELATIONS)))
            continue
        direction = edge.get("direction")
        if direction not in ("directed", "bidirectional", "undirected"):
            issues.append(make_issue("edge_direction", "edge.direction must be explicit: directed/bidirectional/undirected", eid))
        elif kind in UNDIRECTED_KINDS and direction == "directed":
            issues.append(make_issue("relation_direction", f"{kind} cannot be directed in this graphic grammar", eid))
        elif kind not in UNDIRECTED_KINDS and direction == "undirected":
            issues.append(make_issue("relation_direction", f"{kind} requires directed or explicitly bidirectional direction", eid))
        route = edge.get("route", "straight")
        if route not in ("straight", "orthogonal", "explicit"):
            issues.append(make_issue("edge_route", "route must be straight/orthogonal/explicit", eid))
            continue
        if route == "explicit" and (not isinstance(edge.get("waypoints"), list) or not edge.get("waypoints")):
            issues.append(make_issue("edge_waypoints", "explicit route needs at least one waypoint", eid))
            continue
        for port_key, node_id in (("src_interface", src_id), ("dst_interface", dst_id)):
            port = edge.get(port_key)
            if port is not None and interface_point(node_map[node_id], port) is None:
                issues.append(make_issue("interface_reference", f"{port_key} {port!r} does not exist on {node_id!r}", eid))
        routed = route_edge(edge, node_map[src_id], node_map[dst_id])
        if routed["start_boundary_error"] > 0.01 or routed["end_boundary_error"] > 0.01:
            issues.append(make_issue("endpoint_boundary", "edge endpoint is not on the declared node boundary/interface", eid,
                                     start_error=routed["start_boundary_error"], end_error=routed["end_boundary_error"]))
        if len(routed["points"]) < 2 or all(distance(a, b) <= EPS for a, b in zip(routed["points"], routed["points"][1:])):
            issues.append(make_issue("degenerate_edge", "edge has no non-zero path segment", eid))
        for waypoint in edge.get("waypoints", []) if isinstance(edge.get("waypoints"), list) else []:
            wp = point(waypoint) if isinstance(waypoint, dict) else (number(waypoint[0]), number(waypoint[1])) if isinstance(waypoint, list) and len(waypoint) == 2 else None
            if wp and (shape_contains(node_map[src_id], wp, -0.01) or shape_contains(node_map[dst_id], wp, -0.01)):
                issues.append(make_issue("waypoint_inside_node", "explicit waypoint lies inside an endpoint node", eid, waypoint=list(wp)))
        for p in routed["points"]:
            if not (-0.01 <= p[0] <= canvas_w + 0.01 and -0.01 <= p[1] <= canvas_h + 0.01):
                issues.append(make_issue("canvas_bounds", "edge path extends outside canvas", eid, point=p))
        src_parent = node_map[src_id].get("parent")
        dst_parent = node_map[dst_id].get("parent")
        src_root = root_region(src_parent if isinstance(src_parent, str) else None)
        dst_root = root_region(dst_parent if isinstance(dst_parent, str) else None)
        cross = edge.get("cross_region")
        routed["src_region"] = src_parent
        routed["dst_region"] = dst_parent
        routed["src_root_region"] = src_root
        routed["dst_root_region"] = dst_root
        routed["cross_region"] = cross
        if src_parent != dst_parent and cross is not True:
            issues.append(make_issue("cross_region_flag", f"edge crosses regions {src_parent!r}->{dst_parent!r}; cross_region:true is required", eid))
        if src_parent == dst_parent and cross is True:
            issues.append(make_issue("cross_region_flag", "cross_region:true contradicts actual endpoint parent regions", eid,
                                     src_region=src_parent, dst_region=dst_parent))
        geometry["edges"][eid] = routed
        if config.get("domain") == "q3" and kind == "modify" and edge.get("label") is None and isinstance(edge.get("modification"), str):
            edge["label"] = edge["modification"]
        if edge.get("label") is not None:
            label = edge.get("label")
            if not isinstance(label, str) or not label:
                issues.append(make_issue("edge_label", "edge label must be a non-empty string when supplied", eid))
                continue
            size = int(number(edge.get("font_size"), 13))
            label_width = max(meter.width(line, size) for line in label.split("\n")) + 14
            label_height = len(label.split("\n")) * size * 1.25 + 8
            lx, ly = path_length_point(routed["points"], number(edge.get("label_position"), 0.5))
            label_box = (lx - label_width / 2, ly - label_height - 5, label_width, label_height)
            routed["label_box"] = list(label_box)
            add_text(eid, "edge", label, label_box, size, padding=2)
    # A segment may touch its own endpoint nodes but may not cross any other node.
    for eid, routed in geometry["edges"].items():
        endpoints = {routed["src"], routed["dst"]}
        points = routed["points"]
        for node in nodes:
            if node.get("id") in endpoints:
                continue
            for a, b in zip(points, points[1:]):
                if segment_hits_node((a[0], a[1]), (b[0], b[1]), node):
                    issues.append(make_issue("edge_crosses_node", f"edge crosses non-endpoint node {node.get('id')!r}", eid,
                                             node=node.get("id"), segment=[a, b]))
                    break
    edge_items = list(geometry["edges"].items())
    for index, (first_id, first) in enumerate(edge_items):
        first_points = [(a, b) for a, b in zip(first["points"], first["points"][1:])]
        for second_id, second in edge_items[index + 1:]:
            second_points = [(a, b) for a, b in zip(second["points"], second["points"][1:])]
            shared = {first["src"], first["dst"]} & {second["src"], second["dst"]}
            shared_coords: list[tuple[float, float]] = []
            if shared:
                shared_coords = [(first["start"][0], first["start"][1]), (first["end"][0], first["end"][1])]
            collision = None
            for a, b in first_points:
                for c, d in second_points:
                    kind, location = segment_intersection((a[0], a[1]), (b[0], b[1]), (c[0], c[1]), (d[0], d[1]))
                    if kind == "none":
                        continue
                    if location is not None and any(close_point(location, common) for common in shared_coords):
                        continue
                    collision = {"kind": kind, "location": list(location) if location else None,
                                 "first_segment": [a, b], "second_segment": [c, d]}
                    break
                if collision:
                    break
            if collision:
                issues.append(make_issue("edge_crossing", f"edge intersects {second_id!r}", first_id,
                                         other=second_id, **collision))
    # Legend uses exact category/kind coverage; missing and unused entries are both errors.
    used_nodes = {str(node.get("category")) for node in nodes if isinstance(node.get("category"), str)}
    used_edges = {str(edge.get("kind")) for edge in edges if edge.get("kind") in RELATIONS}
    category_styles: dict[str, list[dict[str, Any]]] = {}
    for node in nodes:
        category = node.get("category")
        if not isinstance(category, str) or not category:
            continue
        encoded_channels = set(node.get("_encoded_channels", [])) if isinstance(node.get("_encoded_channels"), list) else set()
        signature = [node.get("shape"),
                     "data-driven" if "fill" in encoded_channels else node.get("fill", "#edf3f8"),
                     node.get("stroke", "#334e68"),
                     "data-driven" if "stroke_width" in encoded_channels else number(node.get("stroke_width"), 1.6)]
        category_styles.setdefault(category, []).append({"node": node.get("id"), "signature": signature})
    for category, styled_nodes in sorted(category_styles.items()):
        signatures = {json.dumps(item["signature"], ensure_ascii=False) for item in styled_nodes}
        if len(signatures) > 1:
            issues.append(make_issue("legend_inconsistent_encoding", f"node category {category!r} uses multiple shape/fill/stroke encodings without distinct legend categories", "legend",
                                     category=category, nodes=styled_nodes))
    mappings: list[dict[str, Any]] = []
    mapped: set[tuple[str, str]] = set()
    if isinstance(legend, dict):
        x, y, w, _ = bbox(legend)
        height = number(legend.get("height"), 48 + 32 * len(legend_items))
        legend["height"] = height
        lid = str(legend.get("id"))
        if w <= 0 or height <= 0 or not box_inside((x, y, w, height), (0, 0, canvas_w, canvas_h)):
            issues.append(make_issue("canvas_bounds", "legend has invalid size or extends outside canvas", lid,
                                     box=[x, y, w, height]))
        add_text(lid, "legend_title", str(legend.get("title", "Legend")), (x + 10, y + 8, max(0, w - 20), 25), int(number(legend.get("font_size"), 15)), align="left")
        for index, item in enumerate(legend_items):
            entry_type, category = item.get("entry_type"), item.get("category")
            iid = str(item.get("id"))
            if entry_type in ("node_category", "edge_kind"):
                element_type = "node" if entry_type == "node_category" else "edge"
                key = (element_type, str(category))
                if key in mapped:
                    issues.append(make_issue("legend_duplicate", f"duplicate generated legend mapping {key}", iid))
                else:
                    mapped.add(key)
                    count = sum(1 for value in (nodes if element_type == "node" else edges)
                                if value.get("category" if element_type == "node" else "kind") == category)
                    mappings.append({"legend_item_id": iid, "encoding_id": item.get("encoding_id"),
                                     "element_type": element_type, "category": category,
                                     "used": True, "element_count": count, "generated": True})
                label = str(item.get("label", ""))
            else:
                low, high = item.get("domain", [0, 0])
                label = f"{item.get('label', '')} ({item.get('unit', '')}) {low:g}–{high:g}"
                mappings.append({"legend_item_id": iid, "encoding_id": item.get("encoding_id"),
                                 "element_type": "data", "target": item.get("target"), "channel": item.get("channel"),
                                 "field": item.get("field"), "domain": item.get("domain"), "range": item.get("range"),
                                 "unit": item.get("unit"), "values": copy.deepcopy(item.get("values", [])), "generated": True})
            item_y = y + 42 + index * 32
            add_text(iid, "legend_item", label, (x + 68, item_y + 3, max(0, w - 80), 25), int(number(item.get("font_size"), 13)), align="left")
        geometry["legend"] = {"box": [x, y, w, height], "mappings": mappings,
                              "generated_from_encodings": True, "entries": copy.deepcopy(legend_items)}
        legend_box = (x, y, w, height)
        for node in nodes:
            if boxes_overlap(legend_box, bbox(node)):
                issues.append(make_issue("legend_collision", f"legend covers node {node.get('id')!r}", lid, node=node.get("id")))
        for annotation in annotations:
            if boxes_overlap(legend_box, bbox(annotation)):
                issues.append(make_issue("legend_collision", f"legend covers annotation {annotation.get('id')!r}", lid, annotation=annotation.get("id")))
        for eid, routed in geometry["edges"].items():
            pseudo = {"x": x, "y": y, "width": w, "height": height, "shape": "rectangle"}
            for a, b in zip(routed["points"], routed["points"][1:]):
                if segment_hits_node((a[0], a[1]), (b[0], b[1]), pseudo):
                    issues.append(make_issue("legend_collision", f"legend covers edge {eid!r}", lid, edge=eid))
                    break
    required = {("node", value) for value in used_nodes} | {("edge", value) for value in used_edges}
    for element_type, category in sorted(required - mapped):
        issues.append(make_issue("legend_missing_category", f"used {element_type} category {category!r} has no generated legend row", "legend",
                                 element_type=element_type, category=category))
    domain_checks = validate_domain(spec, config, regions, nodes, edges, geometry, issues)
    return {
        "issues": issues, "geometry": geometry, "evidence": evidence,
        "sources": source_verifier.records, "domain_checks": domain_checks,
        "text_metric_method": meter.method, "canvas": {"width": canvas_w, "height": canvas_h},
        "node_count": len(nodes), "edge_count": len(edges),
        "used_node_categories": sorted(used_nodes), "used_edge_kinds": sorted(used_edges),
        "effective_spec": spec, "generated_legend_entries": legend_entries,
    }


def validate_domain(spec: dict[str, Any], config: dict[str, Any], regions: list[dict[str, Any]],
                    nodes: list[dict[str, Any]], edges: list[dict[str, Any]], geometry: dict[str, Any],
                    issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    domain = config.get("domain")
    checks: list[dict[str, Any]] = []
    before = len(issues)
    if not nodes:
        issues.append(make_issue("domain_empty", "domain graph has no source-bound nodes"))
    if domain == "q1":
        if not edges:
            issues.append(make_issue("q1_no_relationship", "relationship schematic needs at least one explicit source-bound relation"))
        checks.append({"check": "Q1 generic relationship structure", "nodes": len(nodes), "edges": len(edges)})
    elif domain == "q3":
        allowed = set(config.get("entity_types", []))
        allowed_regions = set(config.get("region_types", []))
        allowed_relations = set(config.get("relation_kinds", []))
        region_map = {region.get("id"): region for region in regions if isinstance(region.get("id"), str)}
        node_map = {node.get("id"): node for node in nodes if isinstance(node.get("id"), str)}
        invalid_entities: list[str] = []
        instances: dict[str, list[dict[str, Any]]] = {}
        for region in regions:
            rid = str(region.get("id"))
            if region.get("region_type") not in allowed_regions:
                issues.append(make_issue("q3_region_type", f"region_type {region.get('region_type')!r} is not declared/allowed", rid,
                                         allowed=sorted(allowed_regions)))
        for node in nodes:
            entity_type = node.get("entity_type")
            nid = str(node.get("id"))
            entity_id = node.get("entity_id")
            if entity_type not in allowed:
                invalid_entities.append(nid)
                issues.append(make_issue("q3_entity_type", f"biological entity_type {entity_type!r} is not declared/allowed; compartments must be regions", nid,
                                         allowed=sorted(allowed)))
            if entity_type == "compartment":
                issues.append(make_issue("q3_compartment_as_node", "a compartment is a region, not a biological display node", nid))
            if not isinstance(entity_id, str) or not ID_RE.fullmatch(entity_id):
                issues.append(make_issue("q3_entity_id", "node needs a stable XML-safe entity_id distinct from its display-instance id", nid))
            else:
                instances.setdefault(entity_id, []).append(node)
            if not isinstance(node.get("canonical_name"), str) or not node.get("canonical_name"):
                issues.append(make_issue("q3_canonical_name", "node needs an exact source-bound canonical_name; labels alone are not identity", nid))
            if not isinstance(node.get("parent"), str):
                issues.append(make_issue("q3_compartment", "biological entity needs an explicit parent compartment/region", nid))
            if "membrane_span" in node and not isinstance(node.get("membrane_span"), bool):
                issues.append(make_issue("q3_membrane_span_type", "membrane_span must be an explicit boolean when supplied", nid))
            if node.get("membrane_span") is True:
                parent = region_map.get(node.get("parent"))
                if not parent or parent.get("region_type") != "membrane":
                    issues.append(make_issue("q3_membrane_parent", "membrane_span instance must have a region_type=membrane parent", nid))
            if entity_type == "gene" and node.get("italic") is not True:
                issues.append(make_issue("q3_gene_style", "gene display instances require explicit italic:true; never infer this from spelling", nid))
            if entity_type != "gene" and node.get("italic") is True:
                issues.append(make_issue("q3_entity_style", "italic:true is reserved for explicit gene display instances in this grammar", nid))
            if entity_type == "complex":
                members = node.get("complex_members")
                valid_members = isinstance(members, list) and bool(members)
                total = 0
                if valid_members:
                    for member in members:
                        if not isinstance(member, dict) or not isinstance(member.get("entity_id"), str) or not member.get("entity_id"):
                            valid_members = False
                            break
                        stoichiometry = member.get("stoichiometry", 1)
                        if not isinstance(stoichiometry, int) or isinstance(stoichiometry, bool) or stoichiometry < 1:
                            valid_members = False
                            break
                        total += stoichiometry
                if not valid_members or total < 2:
                    issues.append(make_issue("q3_complex_members", "complex needs complex_members with entity_id/stoichiometry and total stoichiometry >=2", nid))
        for entity_id, entity_nodes in instances.items():
            types = {node.get("entity_type") for node in entity_nodes}
            names = {node.get("canonical_name") for node in entity_nodes}
            if len(types) != 1 or len(names) != 1:
                issues.append(make_issue("q3_entity_identity_conflict", "one entity_id cannot change entity_type or canonical_name across display instances", entity_id,
                                         types=sorted(map(str, types)), names=sorted(map(str, names))))
            if len(entity_nodes) > 1:
                states = [(node.get("state"), node.get("parent")) for node in entity_nodes]
                if any(not isinstance(node.get("state"), str) or not node.get("state") for node in entity_nodes) or len(set(states)) != len(states):
                    issues.append(make_issue("q3_instance_state", "multiple display instances of one entity need distinct explicit state/parent pairs", entity_id))
        for edge in edges:
            eid, kind = str(edge.get("id")), edge.get("kind")
            if kind not in allowed_relations:
                issues.append(make_issue("q3_relation_kind", f"Q3 relation kind {kind!r} is not one of activation/inhibition/bind/modify/transport", eid,
                                         allowed=sorted(allowed_relations)))
            if kind in ("activation", "inhibition", "modify", "transport") and edge.get("direction") != "directed":
                issues.append(make_issue("q3_direction", f"{kind} requires explicit directed source->target orientation", eid))
            if kind == "bind" and edge.get("direction") != "undirected":
                issues.append(make_issue("q3_bind_direction", "binding is non-directional and requires direction=undirected with open/circle ends, never an arrow", eid))
            if not isinstance(edge.get("cross_region"), bool):
                issues.append(make_issue("q3_cross_region", "Q3 edge needs explicit boolean cross_region", eid))
            if kind == "modify":
                modification = edge.get("modification")
                if not isinstance(modification, str) or not modification:
                    issues.append(make_issue("q3_modification", "modify edge needs an exact source-bound modification qualifier such as phosphorylation", eid))
                elif isinstance(edge.get("label"), str) and modification not in edge.get("label", ""):
                    issues.append(make_issue("q3_modification_label", "visible modify label must retain the declared modification qualifier", eid,
                                             modification=modification, label=edge.get("label")))
            if kind == "transport":
                src, dst = node_map.get(edge.get("src")), node_map.get(edge.get("dst"))
                transported = edge.get("transported_entity_id")
                if not isinstance(transported, str) or not transported:
                    issues.append(make_issue("q3_transport_identity", "transport needs transported_entity_id to preserve cargo identity", eid))
                elif not src or not dst or src.get("entity_id") != transported or dst.get("entity_id") != transported:
                    issues.append(make_issue("q3_transport_identity", "transport source and target display instances must have the same transported entity_id", eid,
                                             transported_entity_id=transported))
                scope = edge.get("transport_scope")
                if scope not in ("intercompartmental", "intracompartmental"):
                    issues.append(make_issue("q3_transport_scope", "transport_scope must be intercompartmental or intracompartmental", eid))
                elif src and dst:
                    different = src.get("parent") != dst.get("parent")
                    if (scope == "intercompartmental") != different:
                        issues.append(make_issue("q3_transport_scope", "transport_scope contradicts actual source/target parent compartments", eid,
                                                 source_parent=src.get("parent"), target_parent=dst.get("parent"), scope=scope))
                if edge.get("from_region") != (src or {}).get("parent") or edge.get("to_region") != (dst or {}).get("parent"):
                    issues.append(make_issue("q3_transport_direction", "transport from_region/to_region must equal source/target instance parents in the declared direction", eid,
                                             from_region=edge.get("from_region"), to_region=edge.get("to_region")))
            if kind == "transport" and "medium" in edge and not isinstance(edge.get("medium"), str):
                issues.append(make_issue("q3_transport_medium", "transport medium must be an exact source-bound string when supplied", eid))
        checks.extend([
            {"check": "Q3 entity/instance identity, gene/protein/complex and region semantics", "allowed": sorted(allowed), "invalid": invalid_entities,
             "entities": len(instances), "instances": len(nodes)},
            {"check": "Q3 activation/inhibition/bind/modify/transport direction and qualifiers", "edge_count": len(edges)},
            {"check": "Q3 explicit cross-compartment and membrane-spanning geometry", "cross_region_edges": sum(1 for edge in edges if edge.get("cross_region") is True),
             "membrane_spanning_instances": sum(1 for node in nodes if node.get("membrane_span") is True)},
            {"check": "Q3 source-valued generated visual encodings", "encodings": len(spec.get("encodings", [])) if isinstance(spec.get("encodings"), list) else 0},
        ])
    elif domain == "q4":
        allowed = set(config.get("entity_types", []))
        parts = [node for node in nodes if node.get("entity_type") == "part"]
        steps = [node for node in nodes if node.get("entity_type") == "step"]
        for node in nodes:
            nid = str(node.get("id"))
            if node.get("entity_type") not in allowed:
                issues.append(make_issue("q4_entity_type", f"apparatus/route entity_type {node.get('entity_type')!r} is not declared/allowed", nid))
        connected: set[str] = set()
        for edge in edges:
            connected.update((edge.get("src"), edge.get("dst")))
            eid, kind = str(edge.get("id")), edge.get("kind")
            if kind in ("flow", "transport"):
                if not isinstance(edge.get("medium"), str) or not edge.get("medium"):
                    issues.append(make_issue("q4_medium", "material/energy/information flow needs an explicit source-bound medium", eid))
                if edge.get("direction") != "directed":
                    issues.append(make_issue("q4_material_direction", "Q4 flow/transport must be directed from source interface to target interface", eid))
                if not edge.get("src_interface") or not edge.get("dst_interface"):
                    issues.append(make_issue("q4_interface", "Q4 flow/transport needs explicit src_interface and dst_interface", eid))
            if kind == "sequence":
                src = next((node for node in nodes if node.get("id") == edge.get("src")), None)
                dst = next((node for node in nodes if node.get("id") == edge.get("dst")), None)
                if not src or not dst or src.get("entity_type") != "step" or dst.get("entity_type") != "step":
                    issues.append(make_issue("q4_sequence_nodes", "sequence relation must connect explicit step nodes", eid))
                elif edge.get("direction") == "directed" and number(src.get("step_no"), -1) >= number(dst.get("step_no"), -1):
                    issues.append(make_issue("q4_sequence_order", "forward sequence arrow contradicts step_no ordering; use feedback only for a sourced return", eid,
                                             src_step=src.get("step_no"), dst_step=dst.get("step_no")))
        for part in parts:
            pid = str(part.get("id"))
            if part.get("shape") not in ("rectangle", "rounded"):
                issues.append(make_issue("q4_part_shape", "apparatus part interfaces are exact on rectangle/rounded parts only", pid))
            if not isinstance(part.get("interfaces"), list) or not part.get("interfaces"):
                issues.append(make_issue("q4_part_interface", "apparatus part needs at least one explicit interface", pid))
            if pid not in connected and part.get("standalone") is not True:
                issues.append(make_issue("q4_unconnected_part", "part must connect to an edge or carry explicit standalone:true", pid))
        numbers = [node.get("step_no") for node in steps]
        if any(not isinstance(value, int) or isinstance(value, bool) or value < 1 for value in numbers):
            issues.append(make_issue("q4_step_number", "every step needs a positive integer step_no"))
        elif sorted(numbers) != list(range(1, len(steps) + 1)):
            issues.append(make_issue("q4_step_sequence", "step_no values must be unique and continuous from 1", actual=numbers))
        checks.extend([
            {"check": "Q4 component interfaces and connection closure", "parts": len(parts)},
            {"check": "Q4 continuous step numbers and sequence direction", "steps": sorted(numbers) if all(isinstance(v, int) for v in numbers) else numbers},
            {"check": "Q4 material direction", "flow_edges": sum(1 for edge in edges if edge.get("kind") in ("flow", "transport"))},
        ])
    elif domain == "q5":
        roles = ["problem", "method", "result", "conclusion"]
        panels = [region for region in regions if region.get("panel_role") in roles]
        for role in roles:
            matching = [region for region in panels if region.get("panel_role") == role]
            if len(matching) != 1:
                issues.append(make_issue("q5_panel_role", f"expected exactly one {role} panel, found {len(matching)}", role))
            elif not any(node.get("parent") == matching[0].get("id") for node in nodes):
                issues.append(make_issue("q5_panel_empty", f"{role} panel has no contained source-bound node", str(matching[0].get("id"))))
        orders = [region.get("reading_order") for region in panels]
        if sorted(value for value in orders if isinstance(value, int) and not isinstance(value, bool)) != [1, 2, 3, 4] or len(orders) != 4:
            issues.append(make_issue("q5_reading_order", "four panels need unique integer reading_order 1..4", actual=orders))
        else:
            ordered = sorted(panels, key=lambda item: item["reading_order"])
            previous_role = None
            for region in ordered:
                role = region.get("panel_role")
                expected_role = roles[region["reading_order"] - 1]
                if role != expected_role:
                    issues.append(make_issue("q5_reading_order", f"reading_order {region['reading_order']} must be {expected_role}, not {role}", str(region.get("id"))))
                if previous_role:
                    previous = ordered[region["reading_order"] - 2]
                    px, py = center(previous)
                    cx, cy = center(region)
                    same_row = abs(cy - py) <= max(bbox(previous)[3], bbox(region)[3]) * 0.35
                    if not ((same_row and cx > px) or cy > py + max(bbox(previous)[3], bbox(region)[3]) * 0.35):
                        issues.append(make_issue("q5_visual_order", f"visual positions do not progress {previous_role}->{role} in row-major reading order", str(region.get("id")),
                                                 previous_center=[px, py], current_center=[cx, cy]))
                previous_role = role
        checks.extend([
            {"check": "Q5 problem/method/result/conclusion panel roles", "required": roles, "actual": [region.get("panel_role") for region in panels]},
            {"check": "Q5 visible reading-order badges and row-major geometry", "reading_order": orders},
        ])
    for check in checks:
        check["result"] = "fail" if len(issues) > before else "pass"
        # A domain section's checks are made specific below by copying only relevant failures.
        check["issues"] = [item for item in issues[before:] if item["severity"] == "fail"]
    return checks


def source_attributes(item: dict[str, Any]) -> str:
    source = item.get("source")
    if not isinstance(source, dict):
        return ""
    return f" data-source-id={quoteattr(str(source.get('source_id', '')))} data-source-type={quoteattr(str(source.get('type', '')))}"


def text_svg(element_id: str, text: str, x: float, first_baseline: float, size: int,
             line_height: float, font: str, anchor: str = "middle", fill: str = "#17202a",
             source: dict[str, Any] | None = None, weight: str = "normal", style: str = "") -> str:
    safe_id = quoteattr(element_id)
    source_attr = source_attributes(source) if source is not None else ""
    lines = text.split("\n")
    tspans = []
    for index, line in enumerate(lines):
        dy = 0 if index == 0 else line_height
        tspans.append(f'<tspan x="{fnum(x)}" dy="{fnum(dy)}">{escape(line)}</tspan>')
    return (f'<text id={safe_id} x="{fnum(x)}" y="{fnum(first_baseline)}" text-anchor="{anchor}" '
            f'font-family={quoteattr(font)} font-size="{size}" font-weight="{weight}" fill="{fill}" '
            f'xml:space="preserve" aria-label={quoteattr(text)} style="{style}"{source_attr}>' + "".join(tspans) + "</text>")


def marker_defs() -> str:
    return """
<marker id="marker-arrow" viewBox="0 0 10 8" refX="10" refY="4" markerWidth="10" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path d="M 0 0 L 10 4 L 0 8 z" fill="context-stroke"/></marker>
<marker id="marker-open-arrow" viewBox="0 0 10 8" refX="10" refY="4" markerWidth="10" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path d="M 0 0 L 10 4 L 0 8" fill="none" stroke="context-stroke" stroke-width="1.8"/></marker>
<marker id="marker-inhibition" viewBox="-10 -10 20 20" refX="0" refY="0" markerWidth="16" markerHeight="16" markerUnits="userSpaceOnUse" orient="auto"><path id="inhibition-t-bar" d="M 0 -7 L 0 7" fill="none" stroke="context-stroke" stroke-width="2.6"/></marker>
<marker id="marker-bind" viewBox="-6 -6 12 12" refX="0" refY="0" markerWidth="10" markerHeight="10" markerUnits="userSpaceOnUse" orient="auto"><circle cx="0" cy="0" r="4" fill="#ffffff" stroke="context-stroke" stroke-width="1.8"/></marker>
<marker id="marker-diamond" viewBox="-6 -6 12 12" refX="5" refY="0" markerWidth="11" markerHeight="11" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path d="M -5 0 L 0 -4 L 5 0 L 0 4 z" fill="context-stroke"/></marker>
<marker id="marker-square" viewBox="-5 -5 10 10" refX="0" refY="0" markerWidth="9" markerHeight="9" markerUnits="userSpaceOnUse" orient="auto"><rect x="-3" y="-3" width="6" height="6" fill="#ffffff" stroke="context-stroke" stroke-width="1.5"/></marker>
"""


def node_shape_svg(node: dict[str, Any], element_id: str | None = None, legend_box: tuple[float, float, float, float] | None = None) -> str:
    nid = element_id or str(node.get("id"))
    x, y, w, h = legend_box or bbox(node)
    fill = str(node.get("fill", "#edf3f8"))
    stroke = str(node.get("stroke", "#334e68"))
    width = number(node.get("stroke_width"), 1.6)
    semantic = ""
    if node.get("entity_id") is not None:
        semantic += f' data-entity-id={quoteattr(str(node.get("entity_id")))} data-entity-type={quoteattr(str(node.get("entity_type", "")))}'
    if node.get("membrane_span") is True:
        semantic += ' data-membrane-span="true"'
    if node.get("computed_encodings"):
        semantic += f' data-computed-encodings={quoteattr(json.dumps(node.get("computed_encodings"), ensure_ascii=False, separators=(",", ":")))}'
    attrs = f'id={quoteattr(nid)} fill={quoteattr(fill)} stroke={quoteattr(stroke)} stroke-width="{fnum(width)}"{semantic}{source_attributes(node)}'
    shape = node.get("shape", "rectangle")
    if shape == "ellipse":
        return f'<ellipse {attrs} cx="{fnum(x+w/2)}" cy="{fnum(y+h/2)}" rx="{fnum(w/2)}" ry="{fnum(h/2)}"/>'
    if shape == "diamond":
        pts = " ".join(f"{fnum(px)},{fnum(py)}" for px, py in ((x+w/2,y),(x+w,y+h/2),(x+w/2,y+h),(x,y+h/2)))
        return f'<polygon {attrs} points="{pts}"/>'
    radius = min(number(node.get("radius"), min(w,h)*0.16),w/2,h/2) if shape == "rounded" else 0
    return f'<rect {attrs} x="{fnum(x)}" y="{fnum(y)}" width="{fnum(w)}" height="{fnum(h)}" rx="{fnum(radius)}"/>'


def edge_style(edge: dict[str, Any]) -> str:
    style = RELATIONS.get(str(edge.get("kind")), RELATIONS["association"])
    dash = f' stroke-dasharray="{style["dash"]}"' if style["dash"] else ""
    width = number(edge.get("stroke_width"), style["width"]) if "stroke_width" in edge else style["width"]
    return f'stroke="{style["stroke"]}" stroke-width="{fnum(width)}"{dash}'


def edge_markers(edge: dict[str, Any]) -> str:
    kind, direction = edge.get("kind"), edge.get("direction")
    marker = RELATIONS.get(str(kind), {}).get("marker")
    if kind == "bind":
        return ' marker-start="url(#marker-bind)" marker-end="url(#marker-bind)"'
    if kind == "association":
        return ' marker-start="url(#marker-square)" marker-end="url(#marker-square)"'
    target = {"activation": "arrow", "inhibition": "inhibition", "modify": "arrow", "transport": "open-arrow",
              "flow": "arrow", "sequence": "open-arrow", "feedback": "arrow"}.get(str(kind), marker)
    attrs = f' marker-end="url(#marker-{target})"'
    if direction == "bidirectional":
        attrs += f' marker-start="url(#marker-{target})"'
    return attrs


def render_svg(spec: dict[str, Any], analysis: dict[str, Any], font_family: str) -> str:
    """Render the supplied science plus code-computed encodings and generated legend."""
    spec = analysis.get("effective_spec", spec)
    canvas = spec.get("canvas", {})
    width, height = number(canvas.get("width"), 1200), number(canvas.get("height"), 800)
    title = spec.get("title", {}) if isinstance(spec.get("title"), dict) else {}
    geometry = analysis["geometry"]
    text_map = {(item["kind"], item["element_id"]): item for item in geometry["text_boxes"]}
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" width="{fnum(width)}px" height="{fnum(height)}px" viewBox="0 0 {fnum(width)} {fnum(height)}" role="img" aria-label={quoteattr(str(title.get("text", "Source-bound diagram")))}>',
           '<title>Source-constrained editable scientific diagram</title>', '<defs>', marker_defs(), '</defs>',
           f'<rect id="canvas-background" x="0" y="0" width="{fnum(width)}" height="{fnum(height)}" fill={quoteattr(str(canvas.get("background", "#ffffff")))}/>']
    out.append('<g id="layer-regions" inkscape:groupmode="layer" inkscape:label="regions">')
    for region in spec.get("regions", []):
        if not isinstance(region, dict):
            continue
        x, y, w, h = bbox(region)
        out.append(f'<rect id={quoteattr(str(region.get("id")))} x="{fnum(x)}" y="{fnum(y)}" width="{fnum(w)}" height="{fnum(h)}" rx="10" fill={quoteattr(str(region.get("fill", "#f7f9fb")))} stroke={quoteattr(str(region.get("stroke", "#a8b5c2")))} stroke-width="1.3"{source_attributes(region)}/>')
        if region.get("panel_role"):
            out.append(f'<g id="reading-order:{region.get("id")}" data-derived-from={quoteattr(str(region.get("id")))}><circle cx="{fnum(x+w-22)}" cy="{fnum(y+22)}" r="13" fill="#334e68"/><text x="{fnum(x+w-22)}" y="{fnum(y+27)}" text-anchor="middle" font-family={quoteattr(font_family)} font-size="14" fill="#ffffff">{region.get("reading_order")}</text></g>')
    out.append('</g>')
    out.append('<g id="layer-nodes" inkscape:groupmode="layer" inkscape:label="nodes">')
    for node in spec.get("nodes", []):
        if isinstance(node, dict):
            out.append(node_shape_svg(node))
            for interface in node.get("interfaces", []) if isinstance(node.get("interfaces", []), list) else []:
                if isinstance(interface, dict):
                    p = interface_point(node, interface.get("id"))
                    if p:
                        out.append(f'<circle id={quoteattr(str(interface.get("id")))} cx="{fnum(p[0])}" cy="{fnum(p[1])}" r="3.4" fill="#ffffff" stroke="#334e68" stroke-width="1.2" data-node={quoteattr(str(node.get("id")))}{source_attributes(interface)}/>')
    out.append('</g>')
    out.append('<g id="layer-edges" inkscape:groupmode="layer" inkscape:label="edges">')
    for edge in spec.get("edges", []):
        if not isinstance(edge, dict) or edge.get("id") not in geometry["edges"] or edge.get("kind") not in RELATIONS:
            continue
        route = geometry["edges"][edge["id"]]
        semantics = f' data-direction={quoteattr(str(edge.get("direction")))}'
        if edge.get("transported_entity_id") is not None:
            semantics += f' data-transported-entity-id={quoteattr(str(edge.get("transported_entity_id")))} data-from-region={quoteattr(str(edge.get("from_region")))} data-to-region={quoteattr(str(edge.get("to_region")))}'
        if edge.get("modification") is not None:
            semantics += f' data-modification={quoteattr(str(edge.get("modification")))}'
        if edge.get("computed_encodings"):
            semantics += f' data-computed-encodings={quoteattr(json.dumps(edge.get("computed_encodings"), ensure_ascii=False, separators=(",", ":")))}'
        out.append(f'<path id={quoteattr(str(edge.get("id")))} d={quoteattr(route["d"])} fill="none" {edge_style(edge)} stroke-linecap="round" stroke-linejoin="round"{edge_markers(edge)} data-src={quoteattr(str(edge.get("src")))} data-dst={quoteattr(str(edge.get("dst")))} data-kind={quoteattr(str(edge.get("kind")))}{semantics} data-start={quoteattr(fnum(route["start"][0])+","+fnum(route["start"][1]))} data-end={quoteattr(fnum(route["end"][0])+","+fnum(route["end"][1]))}{source_attributes(edge)}/>')
    out.append('</g>')
    out.append('<g id="layer-labels" inkscape:groupmode="layer" inkscape:label="labels">')
    title_record = text_map.get(("title", str(title.get("id"))))
    if title_record:
        x, y, w, h = title_record["box"]
        lines = title_record["lines"]
        tx = x + (w / 2 if title_record["align"] == "center" else 0)
        anchor = "middle" if title_record["align"] == "center" else "start"
        out.append(text_svg(str(title.get("id")), str(title.get("text", "")), tx, y + title_record["font_size"], title_record["font_size"], title_record["line_height"], font_family, anchor, source=title, weight="bold"))
    for region in spec.get("regions", []):
        if not isinstance(region, dict):
            continue
        rid = str(region.get("id"))
        record = text_map.get(("region", rid))
        if record:
            x, y, _, _ = record["box"]
            out.append(text_svg("text:"+rid, str(region.get("label", "")), x, y + record["font_size"], record["font_size"], record["line_height"], font_family, "start", source=region, weight="bold"))
    for node in spec.get("nodes", []):
        if not isinstance(node, dict):
            continue
        nid = str(node.get("id"))
        record = text_map.get(("node", nid))
        if record:
            x, y, w, h = record["box"]
            total_h = record["measured_height"]
            first = y + max(0, (h-total_h)/2) + record["font_size"]
            style = "font-style:italic" if node.get("italic") is True else ""
            out.append(text_svg("text:"+nid, str(node.get("label", "")), x+w/2, first, record["font_size"], record["line_height"], font_family, "middle", source=node, style=style))
    for edge in spec.get("edges", []):
        if not isinstance(edge, dict) or not isinstance(edge.get("label"), str) or edge.get("id") not in geometry["edges"]:
            continue
        eid = str(edge.get("id"))
        record = text_map.get(("edge", eid))
        if record:
            x, y, w, h = record["box"]
            out.append(f'<rect id="edge-label-background:{eid}" x="{fnum(x)}" y="{fnum(y)}" width="{fnum(w)}" height="{fnum(h)}" rx="4" fill="#ffffff" fill-opacity="0.94"/>')
            out.append(text_svg("text:"+eid, str(edge.get("label")), x+w/2, y+4+record["font_size"], record["font_size"], record["line_height"], font_family, "middle", source=edge))
    for annotation in spec.get("annotations", []):
        if not isinstance(annotation, dict):
            continue
        aid = str(annotation.get("id"))
        x, y, w, h = bbox(annotation)
        if annotation.get("box") is True:
            out.append(f'<rect id="box:{aid}" x="{fnum(x)}" y="{fnum(y)}" width="{fnum(w)}" height="{fnum(h)}" rx="5" fill={quoteattr(str(annotation.get("fill", "#fff8dc")))} stroke="#b79b52"/>')
        record = text_map.get(("annotation", aid))
        if record:
            anchor = "middle" if record["align"] == "center" else "start"
            tx = x + w/2 if anchor == "middle" else x
            out.append(text_svg(aid, str(annotation.get("text", "")), tx, y+4+record["font_size"], record["font_size"], record["line_height"], font_family, anchor, source=annotation))
    out.append('</g>')
    legend = spec.get("legend")
    out.append('<g id="layer-legend" inkscape:groupmode="layer" inkscape:label="legend">')
    if isinstance(legend, dict) and analysis["geometry"].get("legend"):
        x, y, w, h = analysis["geometry"]["legend"]["box"]
        lid = str(legend.get("id"))
        out.append(f'<rect id={quoteattr(lid)} x="{fnum(x)}" y="{fnum(y)}" width="{fnum(w)}" height="{fnum(h)}" rx="8" fill="#ffffff" stroke="#7f8c8d" stroke-width="1.2"{source_attributes(legend)}/>')
        record = text_map.get(("legend_title", lid))
        if record:
            out.append(text_svg("text:"+lid, str(legend.get("title", "Legend")), x+10, y+8+record["font_size"], record["font_size"], record["line_height"], font_family, "start", source=legend, weight="bold"))
        nodes = [node for node in spec.get("nodes", []) if isinstance(node, dict)]
        entries = analysis["geometry"]["legend"].get("entries", [])
        for index, item in enumerate(entries):
            if not isinstance(item, dict):
                continue
            iid = str(item.get("id"))
            iy = y + 42 + index * 32
            entry_type = item.get("entry_type")
            if entry_type == "node_category":
                prototype = next((node for node in nodes if node.get("category") == item.get("category")), {"shape": "rectangle"})
                visual = dict(prototype)
                visual["id"], visual["source"] = iid, item.get("source")
                visual.pop("computed_encodings", None)
                visual["entity_id"] = "legend-category"
                visual["entity_type"] = "category"
                visual.pop("membrane_span", None)
                if "fill" in visual.get("_encoded_channels", []):
                    visual["fill"] = visual.get("_base_fill", "#ffffff")
                out.append(node_shape_svg(visual, iid, (x+12, iy+5, 34, 20)))
            elif entry_type == "edge_kind":
                prototype = next((edge for edge in spec.get("edges", []) if isinstance(edge, dict) and edge.get("kind") == item.get("category")), {"kind": item.get("category"), "direction": "directed"})
                if prototype.get("kind") in RELATIONS:
                    visual = dict(prototype)
                    visual.pop("stroke_width", None)
                    out.append(f'<path id={quoteattr(iid)} d="M {fnum(x+10)} {fnum(iy+15)} L {fnum(x+52)} {fnum(iy+15)}" fill="none" {edge_style(visual)}{edge_markers(visual)} data-generated-from={quoteattr(str(item.get("encoding_id")))}{source_attributes(item)}/>')
            elif entry_type == "data":
                channel = item.get("channel")
                value_range = item.get("range", [0, 1])
                out.append(f'<g id={quoteattr(iid)} data-generated-from={quoteattr(str(item.get("encoding_id")))}>')
                if channel == "fill":
                    out.append(f'<rect id={quoteattr(iid+":low")} x="{fnum(x+8)}" y="{fnum(iy+6)}" width="22" height="18" fill={quoteattr(str(value_range[0]))} stroke="#607080"/>')
                    out.append(f'<rect id={quoteattr(iid+":high")} x="{fnum(x+36)}" y="{fnum(iy+6)}" width="22" height="18" fill={quoteattr(str(value_range[1]))} stroke="#607080"/>')
                elif channel == "size":
                    out.append(f'<rect id={quoteattr(iid+":low")} x="{fnum(x+10)}" y="{fnum(iy+13)}" width="10" height="10" fill="#edf3f8" stroke="#334e68"/>')
                    out.append(f'<rect id={quoteattr(iid+":high")} x="{fnum(x+34)}" y="{fnum(iy+6)}" width="22" height="22" fill="#edf3f8" stroke="#334e68"/>')
                else:
                    out.append(f'<path id={quoteattr(iid+":low")} d="M {fnum(x+8)} {fnum(iy+10)} L {fnum(x+58)} {fnum(iy+10)}" stroke="#334e68" stroke-width="{fnum(number(value_range[0], 1))}"/>')
                    out.append(f'<path id={quoteattr(iid+":high")} d="M {fnum(x+8)} {fnum(iy+23)} L {fnum(x+58)} {fnum(iy+23)}" stroke="#334e68" stroke-width="{fnum(number(value_range[1], 3))}"/>')
                out.append('</g>')
            record = text_map.get(("legend_item", iid))
            if record:
                low, high = item.get("domain", [None, None]) if entry_type == "data" else (None, None)
                label = f"{item.get('label', '')} ({item.get('unit', '')}) {low:g}–{high:g}" if entry_type == "data" else str(item.get("label", ""))
                out.append(text_svg("text:"+iid, label, x+68, iy+3+record["font_size"], record["font_size"], record["line_height"], font_family, "start", source=item))
    out.append('</g></svg>')
    return "\n".join(out) + "\n"
