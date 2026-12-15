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

SCHEMA_VERSION = "source-constrained-graph/1.0"
RELATIONS: dict[str, dict[str, Any]] = {
    "activation": {"stroke": "#2166ac", "width": 2.4, "dash": None, "marker": "arrow"},
    "inhibition": {"stroke": "#b2182b", "width": 2.4, "dash": None, "marker": "inhibition"},
    "bind": {"stroke": "#7b3294", "width": 2.5, "dash": None, "marker": "bind"},
    "modify": {"stroke": "#008837", "width": 2.3, "dash": "7 3 2 3", "marker": "diamond"},
    "transport": {"stroke": "#008c95", "width": 3.2, "dash": "10 5", "marker": "arrow"},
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
    """Route from actual declared ports; orthogonal segments never use node centres."""
    route = edge.get("route", "straight")
    sc, tc = center(src), center(dst)
    interior: list[tuple[float, float]] = []
    if route == "explicit":
        for waypoint in edge.get("waypoints", []):
            if isinstance(waypoint, dict):
                interior.append(point(waypoint))
            elif isinstance(waypoint, (list, tuple)) and len(waypoint) == 2:
                interior.append((number(waypoint[0]), number(waypoint[1])))
    elif route == "orthogonal":
        # Initial centre-based anchors are used only to find boundaries for edges
        # without declared interfaces. They are replaced below by port-based bends.
        orientation = edge.get("orientation", "horizontal")
        if orientation == "vertical":
            mid_y = number(edge.get("mid"), (sc[1] + tc[1]) / 2.0)
            interior = [(sc[0], mid_y), (tc[0], mid_y)]
        else:
            mid_x = number(edge.get("mid"), (sc[0] + tc[0]) / 2.0)
            interior = [(mid_x, sc[1]), (mid_x, tc[1])]
    anchors = dedupe_points([sc, *interior, tc])
    if len(anchors) < 2:
        anchors = [sc, tc]
    src_toward = next((value for value in anchors[1:] if not close_point(value, sc)), tc)
    dst_toward = next((value for value in reversed(anchors[:-1]) if not close_point(value, tc)), sc)
    start = interface_point(src, edge.get("src_interface")) or ray_boundary(src, src_toward)
    end = interface_point(dst, edge.get("dst_interface")) or ray_boundary(dst, dst_toward)
    if route == "orthogonal":
        orientation = edge.get("orientation", "horizontal")
        if orientation == "vertical":
            mid_y = number(edge.get("mid"), (start[1] + end[1]) / 2.0)
            interior = [(start[0], mid_y), (end[0], mid_y)]
        else:
            mid_x = number(edge.get("mid"), (start[0] + end[0]) / 2.0)
            interior = [(mid_x, start[1]), (mid_x, end[1])]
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


def step_display_label(node: dict[str, Any]) -> str:
    """Render the visible prefix from step_no; raw-label mismatches stay blocking issues."""
    label = str(node.get("label", ""))
    if node.get("entity_type") != "step":
        return label
    match = re.match(r"^(\s*)(\d+)(?=\s|[.、):：-]|$)", label)
    if match:
        return f"{match.group(1)}{node.get('step_no')}{label[match.end():]}"
    return f"{node.get('step_no')} {label}"


def stage_display_label(node: dict[str, Any]) -> str:
    """Expose stage objective, method, inputs and outputs in one editable text node."""
    if node.get("entity_type") != "stage":
        return str(node.get("label", ""))
    label = str(node.get("label", ""))
    heading = label if re.match(r"^\s*\d+(?=\s|[.、):：-]|$)", label) else f"{node.get('stage_no')} {label}"
    lines = [heading, f"目标：{node.get('objective', '')}", f"方法：{node.get('method', '')}"]
    for key, prefix in (("inputs", "输入"), ("outputs", "产出")):
        values = node.get(key, [])
        if isinstance(values, list):
            lines.append(prefix + "：" + "；".join(str(value) for value in values))
    return "\n".join(lines)


def node_display_label(node: dict[str, Any]) -> str:
    return stage_display_label(node) if node.get("entity_type") == "stage" else step_display_label(node)


def edge_display_label(edge: dict[str, Any]) -> str | None:
    if edge.get("label") is not None:
        return str(edge.get("label"))
    if edge.get("kind") in ("flow", "transport") and isinstance(edge.get("medium"), str):
        return edge["medium"]
    return None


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
        # Mirror the locator at evidence root as required by the runtime contract;
        # retain the nested source object for backwards-compatible audit trails.
        for field in ("quote", "page", "line", "row", "column", "value", "bbox"):
            if field in locator:
                evidence[field] = copy.deepcopy(locator[field])
        if kind == "text_quote":
            quote = locator.get("quote")
            page = locator.get("page")
            line = locator.get("line")
            is_pdf = path.suffix.lower() == ".pdf"
            locator_error = False
            if not isinstance(quote, str) or not quote:
                issues.append(make_issue("source_quote", "text_quote locator needs a non-empty quote", element_id))
                evidence["verification"] = {"result": "fail"}
                locator_error = True
            if page is not None and (not isinstance(page, int) or isinstance(page, bool) or page < 1):
                issues.append(make_issue("source_page", "source page must be a positive integer", element_id))
                evidence["verification"] = {"result": "fail"}
                locator_error = True
            if line is not None and (not isinstance(line, int) or isinstance(line, bool) or line < 1):
                issues.append(make_issue("source_line", "text source line must be a positive integer", element_id))
                evidence["verification"] = {"result": "fail"}
                locator_error = True
            if is_pdf and page is None:
                issues.append(make_issue("source_page", "PDF text_quote needs an explicit positive page", element_id))
                evidence["verification"] = {"result": "fail"}
                locator_error = True
            if not is_pdf and line is None:
                issues.append(make_issue("source_line", "plain-text/Markdown text_quote needs an explicit 1-based line", element_id))
                evidence["verification"] = {"result": "fail"}
                locator_error = True
            if not is_pdf and page is not None:
                issues.append(make_issue("source_page", "plain-text/Markdown sources use line, not a fabricated page number", element_id))
                evidence["verification"] = {"result": "fail"}
                locator_error = True
            if is_pdf and line is not None:
                issues.append(make_issue("source_line", "PDF text_quote uses page; visual/extracted line numbers are not certified", element_id))
                evidence["verification"] = {"result": "fail"}
                locator_error = True
            if not locator_error:
                text, error = self._text(source_id, registered, page if is_pdf else None)
                if text is None:
                    issues.append(make_issue("source_quote_unverified", error or "quote could not be checked", element_id, "needs_review"))
                    evidence["verification"] = {"result": "needs_review", "detail": error}
                elif not is_pdf:
                    lines = text.splitlines()
                    if line > len(lines):
                        issues.append(make_issue("source_line", f"text source line {line} exceeds actual line count {len(lines)}", element_id, actual_lines=len(lines)))
                        evidence["verification"] = {"result": "fail", "match": "line_not_found", "actual_lines": len(lines)}
                    elif quote not in lines[line - 1]:
                        issues.append(make_issue("source_quote_mismatch", "quote does not occur on the declared text source line", element_id, declared_line=line))
                        evidence["verification"] = {"result": "fail", "match": "not_found_on_declared_line"}
                    else:
                        evidence["verification"] = {"result": "pass", "match": "exact quote on declared line", "line": line}
                elif quote in text:
                    evidence["verification"] = {"result": "pass", "match": "exact quote on declared PDF page", "page": page}
                elif normalized_space(quote) in normalized_space(text):
                    evidence["verification"] = {"result": "pass", "match": "PDF whitespace-normalized; quote preserved verbatim in evidence", "page": page}
                else:
                    issues.append(make_issue("source_quote_mismatch", "quote does not occur on the declared PDF page", element_id))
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
        for port_index, interface in enumerate(node.get("interfaces", []) if isinstance(node.get("interfaces", []), list) else []):
            if isinstance(interface, dict):
                register(interface, "interface", port_index, f"interface {interface.get('id')} of {node.get('id')}")
    for index, edge in enumerate(edges):
        register(edge, "edge", index, f"{edge.get('src')} {edge.get('kind')} {edge.get('dst')} {edge.get('label', '')}".strip())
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
    legend_items: list[dict[str, Any]] = []
    if legend is not None:
        if not isinstance(legend, dict):
            issues.append(make_issue("legend_type", "legend must be an object", "legend"))
            legend = None
        else:
            register(legend, "legend", 0, str(legend.get("title", "Legend")))
            raw_items = legend.get("items", [])
            if not isinstance(raw_items, list):
                issues.append(make_issue("legend_items_type", "legend.items must be an array", legend.get("id")))
                raw_items = []
            for index, item in enumerate(raw_items):
                if not isinstance(item, dict):
                    issues.append(make_issue("legend_item_type", f"legend item {index} must be an object", legend.get("id")))
                    continue
                legend_items.append(item)
                register(item, "legend_item", index, str(item.get("label", "")))
    elif nodes or edges:
        issues.append(make_issue("legend_missing", "a source-bound legend is required when graph elements are used", "legend"))
    source_verifier = SourceVerifier(spec, case_dir, spec_path)
    issues.extend(source_verifier.issues)
    evidence: list[dict[str, Any]] = []
    for element_id, kind, claim, locator in element_sources:
        record, source_issues = source_verifier.evidence(element_id, kind, claim, locator)
        evidence.append(record)
        issues.extend(source_issues)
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
        add_text(str(node.get("id")), "node", node_display_label(node), (x + 8, y + 6, max(0, w - 16), max(0, h - 12)), int(number(node.get("font_size"), 16)), padding=2)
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
        if route == "orthogonal" and edge.get("orientation", "horizontal") not in ("horizontal", "vertical"):
            issues.append(make_issue("edge_orientation", "orthogonal orientation must be horizontal or vertical", eid))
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
        segments = []
        for a_list, b_list in zip(routed["points"], routed["points"][1:]):
            a, b = (a_list[0], a_list[1]), (b_list[0], b_list[1])
            length = distance(a, b)
            axis_aligned = abs(a[0] - b[0]) <= 1e-5 or abs(a[1] - b[1]) <= 1e-5
            segments.append({"start": list(a), "end": list(b), "length": length, "axis_aligned": axis_aligned})
            if route == "orthogonal" and length > EPS and not axis_aligned:
                issues.append(make_issue("edge_not_orthogonal", "orthogonal route contains a diagonal segment", eid, segment=[a, b]))
        routed["segments"] = segments
        # A route may touch its declared endpoints but must immediately leave the
        # source shape and approach the target from outside, not traverse either.
        for endpoint_node, at_start in ((node_map[src_id], True), (node_map[dst_id], False)):
            if not segments:
                continue
            segment = segments[0] if at_start else segments[-1]
            a = segment["start"] if at_start else segment["end"]
            b = segment["end"] if at_start else segment["start"]
            length = segment["length"]
            if length > 0.01:
                fraction = min(0.05, length / 4.0) / length
                probe = (a[0] + (b[0] - a[0]) * fraction, a[1] + (b[1] - a[1]) * fraction)
                if shape_contains(endpoint_node, probe, -0.001):
                    issues.append(make_issue("endpoint_reentry", "edge enters the interior of an endpoint component beyond its declared boundary", eid,
                                             endpoint=endpoint_node.get("id"), probe=list(probe)))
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
        display_label = edge_display_label(edge)
        if display_label is not None:
            label = display_label
            if not label:
                issues.append(make_issue("edge_label", "edge label/medium must be a non-empty string when displayed", eid))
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
        signature = [node.get("shape"), node.get("fill", "#edf3f8"), node.get("stroke", "#334e68"), number(node.get("stroke_width"), 1.6)]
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
            element_type, category = item.get("element_type"), item.get("category")
            iid = str(item.get("id"))
            key = (str(element_type), str(category))
            if element_type not in ("node", "edge") or not isinstance(category, str) or not category:
                issues.append(make_issue("legend_mapping", "legend item needs element_type=node|edge and exact category/kind", iid))
            elif key in mapped:
                issues.append(make_issue("legend_duplicate", f"duplicate legend mapping {key}", iid))
            else:
                mapped.add(key)
                used = category in (used_nodes if element_type == "node" else used_edges)
                count = sum(1 for value in (nodes if element_type == "node" else edges)
                            if value.get("category" if element_type == "node" else "kind") == category)
                mappings.append({"legend_item_id": iid, "element_type": element_type, "category": category,
                                 "used": used, "element_count": count})
                if not used:
                    issues.append(make_issue("legend_unused", f"legend maps unused {element_type} category {category!r}", iid))
            item_y = y + 42 + index * 32
            add_text(iid, "legend_item", str(item.get("label", "")), (x + 58, item_y + 3, max(0, w - 70), 25), int(number(item.get("font_size"), 13)), align="left")
        geometry["legend"] = {"box": [x, y, w, height], "mappings": mappings}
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
        issues.append(make_issue("legend_missing_category", f"used {element_type} category {category!r} has no legend item", "legend",
                                 element_type=element_type, category=category))
    domain_checks = validate_domain(spec, config, regions, nodes, edges, geometry, issues)
    return {
        "issues": issues, "geometry": geometry, "evidence": evidence,
        "sources": source_verifier.records, "domain_checks": domain_checks,
        "text_metric_method": meter.method, "canvas": {"width": canvas_w, "height": canvas_h},
        "node_count": len(nodes), "edge_count": len(edges),
        "used_node_categories": sorted(used_nodes), "used_edge_kinds": sorted(used_edges),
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
        invalid_entities = []
        for node in nodes:
            entity_type = node.get("entity_type")
            nid = str(node.get("id"))
            if entity_type not in allowed:
                invalid_entities.append(nid)
                issues.append(make_issue("q3_entity_type", f"biological entity_type {entity_type!r} is not declared/allowed", nid,
                                         allowed=sorted(allowed)))
            if not isinstance(node.get("parent"), str):
                issues.append(make_issue("q3_compartment", "biological entity needs an explicit parent compartment/region", nid))
        for edge in edges:
            eid, kind = str(edge.get("id")), edge.get("kind")
            if kind in ("activation", "inhibition", "modify", "transport") and edge.get("direction") != "directed":
                issues.append(make_issue("q3_direction", f"{kind} requires explicit directed source->target orientation", eid))
            if not isinstance(edge.get("cross_region"), bool):
                issues.append(make_issue("q3_cross_region", "Q3 edge needs explicit boolean cross_region", eid))
            if kind == "transport" and "medium" in edge and not isinstance(edge.get("medium"), str):
                issues.append(make_issue("q3_transport_medium", "transport medium must be an exact source-bound string when supplied", eid))
        checks.extend([
            {"check": "Q3 biological entity types", "allowed": sorted(allowed), "invalid": invalid_entities},
            {"check": "Q3 activation/inhibition/transport direction", "edge_count": len(edges)},
            {"check": "Q3 explicit cross-compartment semantics", "cross_region_edges": sum(1 for edge in edges if edge.get("cross_region") is True)},
        ])
    elif domain == "q4":
        allowed = set(config.get("entity_types", []))
        parts = [node for node in nodes if node.get("entity_type") == "part"]
        steps = [node for node in nodes if node.get("entity_type") == "step"]
        stages = [node for node in nodes if node.get("entity_type") == "stage"]
        for node in nodes:
            nid = str(node.get("id"))
            if node.get("entity_type") not in allowed:
                issues.append(make_issue("q4_entity_type", f"apparatus/route entity_type {node.get('entity_type')!r} is not declared/allowed", nid))
        connected: set[str] = set()
        for edge in edges:
            connected.update((edge.get("src"), edge.get("dst")))
            eid, kind = str(edge.get("id")), edge.get("kind")
            src = next((node for node in nodes if node.get("id") == edge.get("src")), None)
            dst = next((node for node in nodes if node.get("id") == edge.get("dst")), None)
            if kind in ("flow", "transport"):
                if not isinstance(edge.get("medium"), str) or not edge.get("medium", "").strip():
                    issues.append(make_issue("q4_medium", "material/energy/information flow needs an explicit source-bound medium", eid))
                if edge.get("label") is not None and edge.get("label") != edge.get("medium"):
                    issues.append(make_issue("q4_medium_label", "visible flow label must equal the canonical source-bound medium", eid,
                                             label=edge.get("label"), medium=edge.get("medium")))
                if edge.get("direction") != "directed":
                    issues.append(make_issue("q4_material_direction", "Q4 flow/transport must be directed from source interface to target interface", eid))
                if not edge.get("src_interface") or not edge.get("dst_interface"):
                    issues.append(make_issue("q4_interface", "Q4 flow/transport needs explicit src_interface and dst_interface", eid))
                routed = geometry.get("edges", {}).get(eid, {})
                segments = routed.get("segments", [])
                if any(segment.get("length", 0) > EPS and not segment.get("axis_aligned") for segment in segments):
                    issues.append(make_issue("q4_pipe_orthogonal", "material/energy/information pipes must contain only horizontal/vertical segments", eid))
                for first, second in zip(segments, segments[1:]):
                    a, b = first["start"], first["end"]
                    c, d = second["start"], second["end"]
                    first_horizontal = abs(a[1] - b[1]) <= 1e-5
                    second_horizontal = abs(c[1] - d[1]) <= 1e-5
                    if first["length"] > EPS and second["length"] > EPS and first_horizontal != second_horizontal:
                        if min(first["length"], second["length"]) < 8.0 - 1e-5:
                            issues.append(make_issue("q4_pipe_corner_clearance", "each segment adjoining a pipe bend must be at least 8px", eid,
                                                     lengths=[first["length"], second["length"]]))
                            break
            if kind == "sequence":
                if not src or not dst or src.get("entity_type") not in ("step", "stage") or dst.get("entity_type") != src.get("entity_type"):
                    issues.append(make_issue("q4_sequence_nodes", "sequence relation must connect two steps or two technical-route stages of the same type", eid))
                else:
                    number_key = "step_no" if src.get("entity_type") == "step" else "stage_no"
                    if edge.get("direction") != "directed":
                        issues.append(make_issue("q4_sequence_direction", "forward sequence arrows must be explicitly directed", eid))
                    if number(src.get(number_key), -1) >= number(dst.get(number_key), -1):
                        issues.append(make_issue("q4_sequence_order", "forward sequence arrow contradicts canonical step/stage numbering; use feedback only for a sourced return", eid,
                                                 src_number=src.get(number_key), dst_number=dst.get(number_key)))
            if kind == "feedback" and src and dst and src.get("entity_type") == dst.get("entity_type") == "step":
                if edge.get("direction") != "directed" or number(src.get("step_no"), -1) <= number(dst.get("step_no"), -1):
                    issues.append(make_issue("q4_feedback_order", "a step feedback arrow must be directed from a later step to an earlier step", eid,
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
        for step in steps:
            match = re.match(r"^\s*(\d+)(?=\s|[.、):：-]|$)", str(step.get("label", "")))
            if match and int(match.group(1)) != step.get("step_no"):
                issues.append(make_issue("q4_step_label", "visible numeric step prefix contradicts canonical step_no", step.get("id"),
                                         label=step.get("label"), step_no=step.get("step_no")))
        stage_numbers = [stage.get("stage_no") for stage in stages]
        if any(not isinstance(value, int) or isinstance(value, bool) or value < 1 for value in stage_numbers):
            issues.append(make_issue("q4_stage_number", "every technical-route stage needs a positive integer stage_no"))
        elif sorted(stage_numbers) != list(range(1, len(stages) + 1)):
            issues.append(make_issue("q4_stage_sequence", "stage_no values must be unique and continuous from 1", actual=stage_numbers))
        for stage in stages:
            sid = str(stage.get("id"))
            for key in ("objective", "method"):
                if not isinstance(stage.get(key), str) or not stage.get(key, "").strip():
                    issues.append(make_issue("q4_stage_metadata", f"technical-route stage needs non-empty source-bound {key}", sid, field=key))
            for key in ("inputs", "outputs"):
                values = stage.get(key)
                if not isinstance(values, list) or not values or any(not isinstance(value, str) or not value.strip() for value in values):
                    issues.append(make_issue("q4_stage_io", f"technical-route stage needs a non-empty string array for {key}", sid, field=key))
            match = re.match(r"^\s*(\d+)(?=\s|[.、):：-]|$)", str(stage.get("label", "")))
            if match and int(match.group(1)) != stage.get("stage_no"):
                issues.append(make_issue("q4_stage_label", "visible numeric stage prefix contradicts canonical stage_no", sid,
                                         label=stage.get("label"), stage_no=stage.get("stage_no")))
            source = stage.get("source", {})
            quote = source.get("quote") if isinstance(source, dict) and source.get("type") == "text_quote" else None
            mapped_values = [stage.get("label"), stage.get("objective"), stage.get("method")]
            for key in ("inputs", "outputs"):
                mapped_values.extend(stage.get(key, []) if isinstance(stage.get(key), list) else [])
            if isinstance(quote, str):
                missing_from_quote = [value for value in mapped_values if isinstance(value, str) and value and value not in quote]
                if missing_from_quote:
                    issues.append(make_issue("q4_stage_source_mapping", "stage label/objective/method/inputs/outputs must occur verbatim in its source quote", sid,
                                             missing_values=missing_from_quote))
        stage_ids = {stage.get("id") for stage in stages}
        stage_connected = {value for edge in edges if edge.get("kind") == "sequence" and edge.get("src") in stage_ids and edge.get("dst") in stage_ids
                           for value in (edge.get("src"), edge.get("dst"))}
        for stage in stages:
            if len(stages) > 1 and stage.get("id") not in stage_connected and stage.get("standalone") is not True:
                issues.append(make_issue("q4_stage_dependency", "each stage in a multi-stage route needs an explicit stage dependency or standalone:true", stage.get("id")))
        checks.extend([
            {"check": "Q4 component interfaces and connection closure", "parts": len(parts)},
            {"check": "Q4 visible step numbers and sequence/feedback direction", "steps": sorted(numbers) if all(isinstance(v, int) for v in numbers) else numbers},
            {"check": "Q4 declared material source-to-target and orthogonal pipe geometry", "flow_edges": sum(1 for edge in edges if edge.get("kind") in ("flow", "transport"))},
            {"check": "Q4 technical-route stages, dependencies and source-bound inputs/outputs", "stages": sorted(stage_numbers) if all(isinstance(v, int) for v in stage_numbers) else stage_numbers},
            {"check": "Q4 source direction wording versus scientific meaning", "result": "info",
             "detail": "The renderer certifies declared src->dst, ports and arrow markers only. The case Agent must compare source direction verbs and scientific meaning with the original material; no language-based direction inference is claimed."},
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
        if check.get("result") != "info":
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
    attrs = f'id={quoteattr(nid)} fill={quoteattr(fill)} stroke={quoteattr(stroke)} stroke-width="{fnum(width)}"{source_attributes(node)}'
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
    return f'stroke="{style["stroke"]}" stroke-width="{style["width"]}"{dash}'


def edge_markers(edge: dict[str, Any]) -> str:
    kind, direction = edge.get("kind"), edge.get("direction")
    marker = RELATIONS.get(str(kind), {}).get("marker")
    if kind == "bind":
        return ' marker-start="url(#marker-bind)" marker-end="url(#marker-bind)"'
    if kind == "association":
        return ' marker-start="url(#marker-square)" marker-end="url(#marker-square)"'
    target = {"activation": "arrow", "inhibition": "inhibition", "modify": "diamond", "transport": "arrow",
              "flow": "arrow", "sequence": "open-arrow", "feedback": "arrow"}.get(str(kind), marker)
    attrs = f' marker-end="url(#marker-{target})"'
    if direction == "bidirectional":
        attrs += f' marker-start="url(#marker-{target})"'
    return attrs


def render_svg(spec: dict[str, Any], analysis: dict[str, Any], font_family: str) -> str:
    """Render only the supplied graph, with deterministic IDs and editable text."""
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
        out.append(f'<path id={quoteattr(str(edge.get("id")))} d={quoteattr(route["d"])} fill="none" {edge_style(edge)} stroke-linecap="round" stroke-linejoin="round"{edge_markers(edge)} data-src={quoteattr(str(edge.get("src")))} data-dst={quoteattr(str(edge.get("dst")))} data-kind={quoteattr(str(edge.get("kind")))} data-direction={quoteattr(str(edge.get("direction")))} data-medium={quoteattr(str(edge.get("medium", "")))} data-src-interface={quoteattr(str(edge.get("src_interface", "")))} data-dst-interface={quoteattr(str(edge.get("dst_interface", "")))} data-start={quoteattr(fnum(route["start"][0])+","+fnum(route["start"][1]))} data-end={quoteattr(fnum(route["end"][0])+","+fnum(route["end"][1]))}{source_attributes(edge)}/>')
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
            out.append(text_svg("text:"+nid, node_display_label(node), x+w/2, first, record["font_size"], record["line_height"], font_family, "middle", source=node, style=style))
    for edge in spec.get("edges", []):
        if not isinstance(edge, dict) or edge_display_label(edge) is None or edge.get("id") not in geometry["edges"]:
            continue
        eid = str(edge.get("id"))
        record = text_map.get(("edge", eid))
        if record:
            x, y, w, h = record["box"]
            out.append(f'<rect id="edge-label-background:{eid}" x="{fnum(x)}" y="{fnum(y)}" width="{fnum(w)}" height="{fnum(h)}" rx="4" fill="#ffffff" fill-opacity="0.94"/>')
            out.append(text_svg("text:"+eid, str(edge_display_label(edge)), x+w/2, y+4+record["font_size"], record["font_size"], record["line_height"], font_family, "middle", source=edge))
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
        for index, item in enumerate(legend.get("items", []) if isinstance(legend.get("items"), list) else []):
            if not isinstance(item, dict):
                continue
            iid = str(item.get("id"))
            iy = y + 42 + index * 32
            if item.get("element_type") == "node":
                prototype = next((node for node in nodes if node.get("category") == item.get("category")), {"shape": "rectangle", "source": item.get("source")})
                visual = dict(prototype)
                visual["id"], visual["source"] = iid, item.get("source")
                out.append(node_shape_svg(visual, iid, (x+12, iy+5, 34, 20)))
            else:
                prototype = next((edge for edge in spec.get("edges", []) if isinstance(edge, dict) and edge.get("kind") == item.get("category")), {"kind": item.get("category"), "direction": "directed"})
                if prototype.get("kind") in RELATIONS:
                    out.append(f'<path id={quoteattr(iid)} d="M {fnum(x+10)} {fnum(iy+15)} L {fnum(x+48)} {fnum(iy+15)}" fill="none" {edge_style(prototype)}{edge_markers(prototype)}{source_attributes(item)}/>')
            record = text_map.get(("legend_item", iid))
            if record:
                out.append(text_svg("text:"+iid, str(item.get("label", "")), x+58, iy+3+record["font_size"], record["font_size"], record["line_height"], font_family, "start", source=item))
    out.append('</g></svg>')
    return "\n".join(out) + "\n"
