#!/usr/bin/env python3
"""Independent source-cell and final-SVG checks for source-value charts."""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from chart import SourceTable, parse_number, sha256_file

TOLERANCE = 0.03  # SVG coordinates are serialized to two decimal places.


def result_check(name: str, problems: list[str], **details: Any) -> dict[str, Any]:
    return {"check": name, "result": "fail" if problems else "pass", "problems": problems[:40], **details}


def verify_source_cells(graph: dict[str, Any], table: SourceTable) -> dict[str, Any]:
    """Recheck every mapping against source records and graph-series values."""
    problems: list[str] = []
    mapping = graph.get("data_map", [])
    points: dict[str, dict[str, Any]] = {}
    for series in graph.get("series", []):
        for point in series.get("points", []):
            mark = str(point.get("mark_id", "<unknown>"))
            if mark in points:
                problems.append(f"duplicate graph-series mark: {mark}")
            else:
                points[mark] = point
    source_path = Path(table.path)
    if not source_path.is_file():
        problems.append(f"source file is no longer readable: {source_path}")
    elif sha256_file(source_path) != table.sha256:
        problems.append(f"source hash changed after parsing: {source_path}")
    for item in mapping:
        mark = str(item.get("mark", "<unknown>"))
        try:
            source_row = int(item["source_row"])
            row = table.row_for_source_row(source_row)
            source_index = source_row - 1 if table.row_numbers is None else table.row_numbers.index(source_row)
            _, expected_line = table.source_location(source_index)
            if item.get("source_line") != expected_line:
                problems.append(f"{mark}: source_line differs from the selected table row convention")
            for prefix in ("x", "y"):
                column = item[f"{prefix}_column"]
                if column not in table.fieldnames:
                    problems.append(f"{mark}: {prefix} column is absent: {column}")
                elif item[f"{prefix}_raw"] != row[column]:
                    problems.append(f"{mark}: {prefix}_raw differs from source row {item['source_row']} column {column}")
            expected_x = parse_number(row[item["x_column"]]) if graph.get("chart_type") in ("line", "scatter") else None
            if item.get("x") != expected_x:
                problems.append(f"{mark}: parsed x differs from its raw source cell or chart encoding")
            if item.get("y") != parse_number(row[item["y_column"]]):
                problems.append(f"{mark}: parsed y differs from its raw source cell")
            error_column = item.get("error_column")
            if error_column:
                if error_column not in table.fieldnames:
                    problems.append(f"{mark}: error column is absent: {error_column}")
                else:
                    if item.get("error_raw") != row[error_column]:
                        problems.append(f"{mark}: error_raw differs from source column {error_column}")
                    if item.get("error") != parse_number(row[error_column]):
                        problems.append(f"{mark}: parsed error differs from its raw source cell")
            if item.get("source_sha256") != table.sha256 or item.get("table") != table.name or item.get("source_path") != table.path:
                problems.append(f"{mark}: source table/path/hash identity differs from selected source")
            point = points.get(mark)
            if point is None:
                problems.append(f"{mark}: data-map entry has no graph-series point")
            else:
                fields = ["source_row", "source_line", "x_raw", "y_raw", "y"]
                if graph.get("chart_type") in ("line", "scatter"):
                    fields.append("x")
                for field in fields:
                    if item.get(field) != point.get(field):
                        problems.append(f"{mark}: data-map {field} differs from its graph-series point")
                if error_column:
                    for field in ("error_raw", "error"):
                        if item.get(field) != point.get(field):
                            problems.append(f"{mark}: data-map {field} differs from its graph-series point")
        except Exception as exc:
            problems.append(f"{mark}: {type(exc).__name__}: {exc}")
    mapped_marks = {str(item.get("mark")) for item in mapping}
    for mark in sorted(set(points) - mapped_marks):
        problems.append(f"{mark}: graph-series point has no data-map entry")
    return result_check("source cells match data map", problems, checked_marks=len(mapping), source_sha256=table.sha256)


def _elements(root: ET.Element) -> tuple[dict[str, ET.Element], list[str]]:
    elements: dict[str, ET.Element] = {}
    problems: list[str] = []
    for element in root.iter():
        element_id = element.attrib.get("id")
        if not element_id:
            continue
        if element_id in elements:
            problems.append(f"duplicate SVG id: {element_id}")
        else:
            elements[element_id] = element
    return elements, problems


def verify_svg_structure(graph: dict[str, Any], svg_path: Path) -> tuple[dict[str, Any], ET.Element | None, dict[str, ET.Element]]:
    problems: list[str] = []
    root = None
    elements: dict[str, ET.Element] = {}
    try:
        root = ET.parse(svg_path).getroot()
        elements, id_problems = _elements(root)
        problems.extend(id_problems)
        expected = {item["mark"] for item in graph.get("data_map", [])}
        actual = {element_id for element_id in elements if element_id.startswith(f"mark-{graph.get('chart_type')}-")}
        for mark in sorted(expected - actual):
            problems.append(f"missing mapped mark: {mark}")
        for mark in sorted(actual - expected):
            problems.append(f"unmapped SVG mark: {mark}")
        for layer in ("layer-data", "layer-axes", "layer-legend"):
            if layer not in elements:
                problems.append(f"missing editable layer: {layer}")
        text_nodes = [element for element in root.iter() if element.tag.rsplit("}", 1)[-1] == "text"]
        if not text_nodes:
            problems.append("SVG has no editable text elements")
        if any(element.tag.rsplit("}", 1)[-1] == "image" for element in root.iter()):
            problems.append("SVG contains a raster image instead of source-only vector marks")
    except Exception as exc:
        problems.append(f"{type(exc).__name__}: {exc}")
    check = result_check("editable SVG structure", problems, mapped_marks=len(graph.get("data_map", [])))
    return check, root, elements


def _close(actual: float, expected: float) -> bool:
    return math.isfinite(actual) and math.isclose(actual, expected, abs_tol=TOLERANCE, rel_tol=0)


def verify_svg_geometry(graph: dict[str, Any], layout: dict[str, Any], root: ET.Element | None, elements: dict[str, ET.Element]) -> dict[str, Any]:
    """Recompute mark/error geometry from graph values and actual plot bounds."""
    problems: list[str] = []
    points = {point["mark_id"]: point for series in graph.get("series", []) for point in series["points"]}
    if root is None:
        return result_check("SVG mark geometry matches source values", ["SVG could not be parsed"], checked_marks=0)
    try:
        bounds = layout["plot_bounds"]
        left, right = float(bounds["left"]), float(bounds["right"])
        top, bottom = float(bounds["top"]), float(bounds["bottom"])
        ymin, ymax = map(float, layout["y_domain"])
        if not ymax > ymin:
            raise ValueError("invalid y domain")

        def sy(value: float) -> float:
            return top + (ymax - value) / (ymax - ymin) * (bottom - top)

        numeric_x = bool(layout.get("numeric_x"))
        x_domain = layout.get("x_domain")
        all_points = list(points.values())
        categories = list(dict.fromkeys(point["x_raw"] for point in all_points))

        def sx(point: dict[str, Any]) -> float:
            if numeric_x:
                xmin, xmax = map(float, x_domain)
                return left + (float(point["x"]) - xmin) / (xmax - xmin) * (right - left)
            index = categories.index(point["x_raw"])
            return left + (index + 0.5) / len(categories) * (right - left)

        chart_type = graph["chart_type"]
        for mark, point in points.items():
            element = elements.get(mark)
            if element is None:
                problems.append(f"{mark}: element unavailable for geometry check")
                continue
            try:
                y = float(point["y"])
                expected_y = sy(y)
                tag = element.tag.rsplit("}", 1)[-1]
                if element.attrib.get("data-value") != point["y_raw"]:
                    problems.append(f"{mark}: SVG data-value differs from graph raw y")
                if element.attrib.get("data-source-row") != str(point["source_row"]):
                    problems.append(f"{mark}: SVG data-source-row differs from source map")
                if chart_type == "bar":
                    if tag != "rect":
                        problems.append(f"{mark}: expected rect, found {tag}")
                        continue
                    svg_y = float(element.attrib["y"])
                    height = float(element.attrib["height"])
                    width = float(element.attrib["width"])
                    x = float(element.attrib["x"])
                    actual_value_y = svg_y + height if y < 0 else svg_y
                    actual_baseline_y = svg_y if y <= 0 else svg_y + height
                    if not _close(actual_value_y, expected_y):
                        problems.append(f"{mark}: y geometry {actual_value_y:.4f} != source-value coordinate {expected_y:.4f}")
                    if not _close(actual_baseline_y, sy(0)):
                        problems.append(f"{mark}: bar baseline {actual_baseline_y:.4f} != zero coordinate {sy(0):.4f}")
                    if width <= 0 or x < left - TOLERANCE or x + width > right + TOLERANCE:
                        problems.append(f"{mark}: bar width/clipping is invalid")
                else:
                    if tag != "circle":
                        problems.append(f"{mark}: expected circle, found {tag}")
                        continue
                    actual_y = float(element.attrib["cy"])
                    actual_x = float(element.attrib["cx"])
                    if not _close(actual_y, expected_y):
                        problems.append(f"{mark}: cy {actual_y:.4f} != source-value coordinate {expected_y:.4f}")
                    if not _close(actual_x, sx(point)):
                        problems.append(f"{mark}: cx {actual_x:.4f} != source-x coordinate {sx(point):.4f}")
                    if not (left - TOLERANCE <= actual_x <= right + TOLERANCE and top - TOLERANCE <= actual_y <= bottom + TOLERANCE):
                        problems.append(f"{mark}: point is clipped outside the plot")
                error = point.get("error")
                error_group = elements.get(f"error-{mark}")
                if error is not None:
                    if error_group is None:
                        problems.append(f"{mark}: mapped error interval has no SVG group")
                    else:
                        lines = [child for child in error_group if child.tag.rsplit("}", 1)[-1] == "line"]
                        if not lines:
                            problems.append(f"{mark}: error group has no interval line")
                        else:
                            actual_top = float(lines[0].attrib["y1"])
                            actual_bottom = float(lines[0].attrib["y2"])
                            if not _close(actual_top, sy(y + float(error))) or not _close(actual_bottom, sy(y - float(error))):
                                problems.append(f"{mark}: error endpoints {actual_top:.4f}/{actual_bottom:.4f} do not match source interval")
                elif error_group is not None:
                    problems.append(f"{mark}: unexpected error interval")
                if chart_type == "bar" and len(all_points) <= 32:
                    label = elements.get(f"label-{mark}")
                    if label is None or "".join(label.itertext()) != point["y_raw"]:
                        problems.append(f"{mark}: displayed value label differs from raw source value")
            except Exception as exc:
                problems.append(f"{mark}: {type(exc).__name__}: {exc}")
    except Exception as exc:
        problems.append(f"geometry setup: {type(exc).__name__}: {exc}")
    return result_check("SVG mark geometry matches source values", problems, checked_marks=len(points), tolerance_svg_units=TOLERANCE)


def verify_svg(graph: dict[str, Any], table: SourceTable | None, svg_path: Path, layout: dict[str, Any]) -> list[dict[str, Any]]:
    structure, root, elements = verify_svg_structure(graph, svg_path)
    checks = []
    if table is not None:
        checks.append(verify_source_cells(graph, table))
    checks.extend([structure, verify_svg_geometry(graph, layout, root, elements)])
    return checks


def verify_source_versions(graph: dict[str, Any]) -> dict[str, Any]:
    problems: list[str] = []
    sources: dict[str, str] = {}
    for item in graph.get("data_map", []):
        sources[str(item.get("source_path"))] = str(item.get("source_sha256"))
    for path, expected in sources.items():
        source = Path(path)
        if not source.is_file():
            problems.append(f"source unavailable: {path}")
        elif sha256_file(source) != expected:
            problems.append(f"source hash mismatch: {path}")
    return result_check("source hashes still match data map", problems, checked_sources=len(sources))
