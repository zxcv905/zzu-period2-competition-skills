#!/usr/bin/env python3
"""Compute source-declared biological visual encodings and a generated legend.

This module never infers values, categories or missing data.  It transforms a
private copy of the Agent-authored graph; the original graph.json is preserved.
"""
from __future__ import annotations

import copy
import math
import re
from typing import Any

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def issue(code: str, message: str, element_id: str | None = None,
          severity: str = "fail", **detail: Any) -> dict[str, Any]:
    value: dict[str, Any] = {"code": code, "severity": severity, "message": message}
    if element_id is not None:
        value["element_id"] = element_id
    if detail:
        value["detail"] = detail
    return value


def finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def pair(value: Any) -> bool:
    return isinstance(value, list) and len(value) == 2 and all(finite(item) for item in value)


def interpolate(low: float, high: float, fraction: float) -> float:
    return low + (high - low) * fraction


def color_at(colors: list[str], fraction: float) -> str:
    first = tuple(int(colors[0][index:index + 2], 16) for index in (1, 3, 5))
    second = tuple(int(colors[1][index:index + 2], 16) for index in (1, 3, 5))
    channels = [int(round(interpolate(a, b, fraction))) for a, b in zip(first, second)]
    return "#" + "".join(f"{channel:02x}" for channel in channels)


def category_key(encoding: dict[str, Any]) -> tuple[str, str] | None:
    channel = encoding.get("channel")
    if channel not in ("category", "relation"):
        return None
    target = "node" if channel == "category" else "edge"
    category = encoding.get("category")
    return (target, str(category)) if isinstance(category, str) and category else None


def prepare_visual_spec(original: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Return an effective render spec, generated legend entries and issues.

    Categorical encodings declare what a node/edge legend row means. Quantitative
    encodings compute fill, size or stroke width from explicit numeric values.
    Generated rows follow first-use order, not a separately maintained legend.
    """
    spec = copy.deepcopy(original)
    issues: list[dict[str, Any]] = []
    legend = spec.get("legend")
    raw_encodings = spec.get("encodings")
    if raw_encodings is None and isinstance(legend, dict) and isinstance(legend.get("items"), list):
        # Read-only compatibility projection for older Agent drafts. New graphs
        # should declare encodings directly; rendering is still generated.
        raw_encodings = []
        for item in legend["items"]:
            if not isinstance(item, dict):
                continue
            raw_encodings.append({
                "id": item.get("id"), "channel": "category" if item.get("element_type") == "node" else "relation",
                "category": item.get("category"), "label": item.get("label"), "source": item.get("source"),
            })
        legend.pop("items", None)
    elif isinstance(legend, dict) and "items" in legend:
        issues.append(issue("q3_legend_manual_items", "legend.items cannot coexist with top-level encodings; use one encoding table and generated rows", legend.get("id")))
    if not isinstance(raw_encodings, list):
        issues.append(issue("q3_encodings", "encodings must be an array; no legend or data scale can be generated", "encodings"))
        raw_encodings = []
    encodings = [item for item in raw_encodings if isinstance(item, dict)]
    if len(encodings) != len(raw_encodings):
        issues.append(issue("q3_encoding_type", "every encoding must be an object", "encodings"))
    spec["encodings"] = encodings
    nodes = [item for item in spec.get("nodes", []) if isinstance(item, dict)] if isinstance(spec.get("nodes"), list) else []
    edges = [item for item in spec.get("edges", []) if isinstance(item, dict)] if isinstance(spec.get("edges"), list) else []
    used_categories = list(dict.fromkeys(str(node.get("category")) for node in nodes if isinstance(node.get("category"), str)))
    used_relations = list(dict.fromkeys(str(edge.get("kind")) for edge in edges if isinstance(edge.get("kind"), str)))
    seen_keys: set[tuple[str, str]] = set()
    categorical: dict[tuple[str, str], dict[str, Any]] = {}
    quantitative: list[dict[str, Any]] = []
    for index, encoding in enumerate(encodings):
        eid = encoding.get("id") if isinstance(encoding.get("id"), str) else f"encodings[{index}]"
        channel = encoding.get("channel")
        if channel not in ("category", "relation", "fill", "size", "stroke_width"):
            issues.append(issue("q3_encoding_channel", "encoding channel must be category/relation/fill/size/stroke_width", eid, actual=channel))
            continue
        if not isinstance(encoding.get("label"), str) or not encoding.get("label"):
            issues.append(issue("q3_encoding_label", "encoding needs a non-empty source-bound label", eid))
        key = category_key(encoding)
        if key is not None:
            if key in seen_keys:
                issues.append(issue("q3_encoding_duplicate", f"duplicate categorical encoding {key}", eid))
                continue
            seen_keys.add(key)
            categorical[key] = encoding
            continue
        if not isinstance(encoding.get("field"), str) or not encoding.get("field"):
            issues.append(issue("q3_encoding_field", "quantitative encoding needs a field", eid))
            continue
        domain, value_range = encoding.get("domain"), encoding.get("range")
        if not pair(domain) or domain[0] >= domain[1]:
            issues.append(issue("q3_encoding_domain", "quantitative domain must be two finite increasing numbers", eid))
            continue
        if channel == "fill":
            valid_range = isinstance(value_range, list) and len(value_range) == 2 and all(isinstance(item, str) and HEX.fullmatch(item) for item in value_range)
        else:
            valid_range = pair(value_range) and value_range[0] > 0 and value_range[1] > 0
        if not valid_range:
            issues.append(issue("q3_encoding_range", "fill range needs two #RRGGBB colors; size/stroke_width range needs two positive numbers", eid))
            continue
        applies_to = encoding.get("applies_to")
        if not isinstance(applies_to, list) or not applies_to or not all(isinstance(item, str) and item for item in applies_to):
            issues.append(issue("q3_encoding_scope", "quantitative encoding applies_to must list explicit node categories or edge kinds", eid))
            continue
        if not isinstance(encoding.get("unit"), str) or not encoding.get("unit"):
            issues.append(issue("q3_encoding_unit", "quantitative encoding needs an explicit unit or 'unitless'", eid))
            continue
        encoding["target"] = "node" if any(category in used_categories for category in applies_to) else "edge" if any(category in used_relations for category in applies_to) else None
        if encoding["target"] is None:
            issues.append(issue("q3_encoding_unused", "quantitative encoding applies to no used node category or edge kind", eid))
            continue
        if any(category in used_categories for category in applies_to) and any(category in used_relations for category in applies_to):
            issues.append(issue("q3_encoding_scope", "one quantitative encoding cannot ambiguously target both nodes and edges", eid))
            continue
        quantitative.append(encoding)
    entries: list[dict[str, Any]] = []
    for category in used_categories:
        key = ("node", category)
        encoding = categorical.get(key)
        if encoding is None:
            issues.append(issue("q3_legend_encoding_missing", f"used node category {category!r} has no category encoding", "encodings", category=category))
            continue
        entries.append({"id": "legend:" + str(encoding.get("id")), "entry_type": "node_category",
                        "encoding_id": encoding.get("id"), "category": category,
                        "label": encoding.get("label"), "source": copy.deepcopy(encoding.get("source"))})
    for kind in used_relations:
        key = ("edge", kind)
        encoding = categorical.get(key)
        if encoding is None:
            issues.append(issue("q3_legend_encoding_missing", f"used edge kind {kind!r} has no relation encoding", "encodings", category=kind))
            continue
        entries.append({"id": "legend:" + str(encoding.get("id")), "entry_type": "edge_kind",
                        "encoding_id": encoding.get("id"), "category": kind,
                        "label": encoding.get("label"), "source": copy.deepcopy(encoding.get("source"))})
    for key, encoding in categorical.items():
        target, category = key
        if category not in (used_categories if target == "node" else used_relations):
            issues.append(issue("q3_encoding_unused", f"categorical encoding {key} is not used by the graph", encoding.get("id")))

    for encoding in quantitative:
        channel, field = encoding["channel"], encoding["field"]
        target = encoding["target"]
        elements = nodes if target == "node" else edges
        matched = [item for item in elements if item.get("category" if target == "node" else "kind") in encoding["applies_to"]]
        low, high = encoding["domain"]
        entry = {"id": "legend:" + str(encoding.get("id")), "entry_type": "data", "encoding_id": encoding.get("id"),
                 "target": target, "channel": channel, "field": field, "label": encoding.get("label"),
                 "unit": encoding.get("unit"), "domain": copy.deepcopy(encoding["domain"]),
                 "range": copy.deepcopy(encoding["range"]), "applies_to": copy.deepcopy(encoding["applies_to"]),
                 "source": copy.deepcopy(encoding.get("source")), "values": []}
        for element in matched:
            element_id = str(element.get("id"))
            encoded_channels = element.setdefault("_encoded_channels", [])
            if channel in encoded_channels:
                issues.append(issue("q3_encoding_conflict", f"multiple {channel} encodings target {element_id}", encoding.get("id")))
                continue
            encoded_channels.append(channel)
            values = element.get("values", {})
            value_sources = element.get("value_sources", {})
            value = values.get(field) if isinstance(values, dict) else None
            computed: dict[str, Any] = {"encoding_id": encoding.get("id"), "field": field, "value": value,
                                        "unit": encoding.get("unit"), "status": "pending"}
            if value is None:
                computed["status"] = "missing_unencoded"
                issues.append(issue("q3_data_value_missing", f"{element_id} has no numeric {field!r}; base style retained without imputation", element_id, "needs_review", encoding=encoding.get("id")))
            elif not finite(value):
                computed["status"] = "invalid_unencoded"
                issues.append(issue("q3_data_value_type", f"{element_id} {field!r} must be a finite number; base style retained", element_id, actual=value))
            elif not low <= value <= high:
                computed["status"] = "out_of_domain_unencoded"
                issues.append(issue("q3_data_value_domain", f"{element_id} {field}={value} is outside declared domain [{low},{high}]; no clamping applied", element_id))
            else:
                fraction = (float(value) - low) / (high - low)
                if channel == "fill":
                    element.setdefault("_base_fill", element.get("fill", "#edf3f8"))
                    element["fill"] = color_at(encoding["range"], fraction)
                    computed["computed"] = element["fill"]
                elif channel == "size":
                    base_width = element.get("base_width", element.get("width"))
                    base_height = element.get("base_height", element.get("height"))
                    if not finite(base_width) or not finite(base_height) or base_width <= 0 or base_height <= 0:
                        issues.append(issue("q3_data_size_base", f"{element_id} needs positive width/height or base_width/base_height", element_id))
                        computed["status"] = "invalid_unencoded"
                    else:
                        element.setdefault("_base_width", base_width)
                        element.setdefault("_base_height", base_height)
                        scale = interpolate(encoding["range"][0], encoding["range"][1], fraction)
                        original_width = element.get("width") if finite(element.get("width")) else base_width
                        original_height = element.get("height") if finite(element.get("height")) else base_height
                        center_x = (element.get("x", 0) if finite(element.get("x", 0)) else 0) + original_width / 2
                        center_y = (element.get("y", 0) if finite(element.get("y", 0)) else 0) + original_height / 2
                        element["width"] = base_width * scale
                        element["height"] = base_height * scale
                        element["x"] = center_x - element["width"] / 2
                        element["y"] = center_y - element["height"] / 2
                        computed["computed"] = {"scale": scale, "width": element["width"], "height": element["height"],
                                                "center": [center_x, center_y]}
                else:
                    element.setdefault("_base_stroke_width", element.get("stroke_width"))
                    width = interpolate(encoding["range"][0], encoding["range"][1], fraction)
                    element["stroke_width"] = width
                    computed["computed"] = width
                if computed["status"] == "pending":
                    computed["status"] = "encoded"
            element.setdefault("computed_encodings", []).append(computed)
            entry["values"].append({"element_id": element_id, **copy.deepcopy(computed)})
            if computed["status"] == "encoded":
                locator = value_sources.get(field) if isinstance(value_sources, dict) else None
                if not isinstance(locator, dict):
                    issues.append(issue("q3_data_value_source", f"{element_id} {field!r} needs value_sources.{field} with an exact cell/quote locator", element_id))
        entries.append(entry)
    return spec, entries, issues
