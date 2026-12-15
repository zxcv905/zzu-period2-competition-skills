#!/usr/bin/env python3
"""Exact-precondition, byte-preserving SVG text edits with a local audit."""
from __future__ import annotations

import copy
import hashlib
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from diagram_engine import SourceVerifier, make_issue


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def target_pattern(element_id: str) -> re.Pattern[str]:
    escaped = re.escape(element_id)
    identifier = r"(?:\"" + escaped + r"\"|'" + escaped + r"')"
    return re.compile(r"(<text\b(?=[^>]*\bid=" + identifier + r")[^>]*>)(.*?)(</text>)", re.S)


def canvas_from_svg(root: ET.Element) -> tuple[float, float] | None:
    view_box = root.attrib.get("viewBox")
    if isinstance(view_box, str):
        try:
            values = [float(value) for value in re.split(r"[\s,]+", view_box.strip())]
            if len(values) == 4 and values[2] > 0 and values[3] > 0:
                return values[2], values[3]
        except ValueError:
            pass
    try:
        width = float(root.attrib.get("width", "").replace("px", ""))
        height = float(root.attrib.get("height", "").replace("px", ""))
        return (width, height) if width > 0 and height > 0 else None
    except ValueError:
        return None


def apply_svg_edit(graph: dict[str, Any], case_dir: Path, spec_path: Path,
                   out: Path, base: str) -> dict[str, Any]:
    """Apply only declared replace_text operations; never rebuild the source SVG."""
    issues: list[dict[str, Any]] = []
    verification: list[dict[str, Any]] = []
    change_log: list[dict[str, Any]] = []
    audit: dict[str, Any] = {"schema": "source-preserving-svg-edit/1.0", "operations": [],
                             "non_target_bytes_preserved": False, "target_element_ids": []}
    if graph.get("schema_version") != "source-constrained-svg-edit/1.0":
        issues.append(make_issue("edit_schema", "edit spec schema_version must be source-constrained-svg-edit/1.0"))
    if graph.get("domain") != "q3" or graph.get("mode") != "source_preserving_svg_edit":
        issues.append(make_issue("edit_mode", "edit spec needs domain=q3 and mode=source_preserving_svg_edit"))
    edit = graph.get("edit")
    if not isinstance(edit, dict):
        edit = {}
        issues.append(make_issue("edit_spec", "edit object with source_id and operations is required"))
    source_id = edit.get("source_id")
    operations = edit.get("operations")
    if not isinstance(operations, list) or not operations:
        issues.append(make_issue("edit_operations", "at least one exact replace_text operation is required"))
        operations = []
    verifier = SourceVerifier(graph, case_dir, spec_path)
    issues.extend(verifier.issues)
    record = next((item for item in verifier.records if item.get("source_id") == source_id), None)
    evidence: list[dict[str, Any]] = []
    original_text: str | None = None
    original_root: ET.Element | None = None
    original_path: Path | None = None
    if not isinstance(source_id, str) or record is None or not record.get("readable"):
        issues.append(make_issue("edit_source", "edit.source_id must resolve to a readable hash-verified original SVG"))
    else:
        original_path = Path(record["resolved_path"])
        declared_hash = record.get("declared_sha256")
        if not isinstance(declared_hash, str) or declared_hash.lower() != record.get("actual_sha256"):
            issues.append(make_issue("edit_source_hash", "original SVG hash is missing or differs from the declared input hash", source_id))
        try:
            original_text = original_path.read_text(encoding="utf-8")
            original_root = ET.fromstring(original_text)
            if not original_root.tag.endswith("svg"):
                raise ValueError("root element is not SVG")
        except Exception as exc:
            issues.append(make_issue("edit_source_svg", f"original SVG cannot be parsed: {type(exc).__name__}: {exc}", source_id))
            original_text = original_root = None
    original_ids: list[str] = []
    if original_root is not None:
        original_ids = [element.attrib["id"] for element in original_root.iter() if element.attrib.get("id")]
        if len(original_ids) != len(set(original_ids)):
            issues.append(make_issue("edit_source_duplicate_ids", "original SVG has duplicate XML IDs; exact preservation preconditions fail"))
    canvas = canvas_from_svg(original_root) if original_root is not None else None
    declared_canvas = graph.get("canvas")
    if canvas is None:
        issues.append(make_issue("edit_canvas", "original SVG needs a positive viewBox or pixel width/height"))
    elif isinstance(declared_canvas, dict):
        try:
            if abs(float(declared_canvas.get("width")) - canvas[0]) > 0.01 or abs(float(declared_canvas.get("height")) - canvas[1]) > 0.01:
                issues.append(make_issue("edit_canvas", "declared canvas does not match original SVG viewBox"))
        except (TypeError, ValueError):
            issues.append(make_issue("edit_canvas", "declared edit canvas is not numeric"))
    current = original_text
    applied = 0
    seen_targets: set[str] = set()
    if current is not None and original_root is not None:
        for index, operation in enumerate(operations):
            op_id = str(operation.get("id", f"operation[{index}]")) if isinstance(operation, dict) else f"operation[{index}]"
            op_audit: dict[str, Any] = {"id": op_id, "result": "pending"}
            if not isinstance(operation, dict) or operation.get("op") != "replace_text":
                issues.append(make_issue("edit_operation_type", "only replace_text is supported by this exact preservation kernel", op_id))
                op_audit["result"] = "fail"
                audit["operations"].append(op_audit)
                continue
            target = operation.get("element_id")
            expected = operation.get("expected")
            new = operation.get("new")
            if not isinstance(target, str) or not target or target in seen_targets:
                issues.append(make_issue("edit_target", "each operation needs one unique non-empty element_id", op_id))
                op_audit["result"] = "fail"
                audit["operations"].append(op_audit)
                continue
            seen_targets.add(target)
            if not isinstance(expected, str) or not isinstance(new, str) or not new or "\n" in new or "\r" in new:
                issues.append(make_issue("edit_text", "expected must be a string and new must be non-empty single-line text", op_id))
                op_audit["result"] = "fail"
                audit["operations"].append(op_audit)
                continue
            target_evidence, target_issues = verifier.evidence(op_id + ":target", "editable_source", f"original SVG text {target}",
                                                               {"source_id": source_id, "type": "editable_source", "element_id": target})
            reason_evidence, reason_issues = verifier.evidence(op_id + ":reason", "edit_reason", f"replace {expected} with {new}", operation.get("source"))
            evidence.extend([target_evidence, reason_evidence])
            issues.extend(target_issues + reason_issues)
            xml_targets = [element for element in original_root.iter() if element.attrib.get("id") == target and element.tag.endswith("text")]
            matches = list(target_pattern(target).finditer(current))
            actual = "".join(xml_targets[0].itertext()) if len(xml_targets) == 1 else None
            if len(xml_targets) != 1 or len(matches) != 1 or actual != expected:
                issues.append(make_issue("edit_precondition", "target must be one existing SVG text element with exact expected content", op_id,
                                         target=target, expected=expected, actual=actual, xml_targets=len(xml_targets), byte_targets=len(matches)))
                op_audit.update({"result": "fail", "element_id": target, "expected": expected, "actual": actual})
                audit["operations"].append(op_audit)
                continue
            match = matches[0]
            before_target = match.group(0)
            replacement = escape(new)
            outside_before = current[:match.start(2)] + current[match.end(2):]
            updated = current[:match.start(2)] + replacement + current[match.end(2):]
            outside_after = updated[:match.start(2)] + updated[match.start(2) + len(replacement):]
            non_target_same = outside_before == outside_after
            if not non_target_same:
                issues.append(make_issue("edit_preservation", "non-target bytes changed during target replacement", op_id))
                op_audit["result"] = "fail"
                audit["operations"].append(op_audit)
                continue
            current = updated
            applied += 1
            op_audit.update({"result": "pass", "op": "replace_text", "element_id": target,
                             "expected": expected, "new": new,
                             "target_before_sha256": digest(before_target),
                             "target_after_sha256": digest(match.group(1) + replacement + match.group(3)),
                             "non_target_sha256": digest(outside_before), "non_target_bytes_preserved": True,
                             "reason_evidence_id": op_id + ":reason"})
            audit["operations"].append(op_audit)
            change_log.append({"file": base + ".svg", "change": f"replace_text {target}: {expected!r} -> {new!r}",
                               "reason": f"exact target precondition and source evidence {op_id}:reason; non-target bytes unchanged"})
    svg_path: Path | None = None
    final_ids: list[str] = []
    image_counts = [0, 0]
    if current is not None and applied:
        try:
            final_root = ET.fromstring(current)
            final_ids = [element.attrib["id"] for element in final_root.iter() if element.attrib.get("id")]
            image_counts = [sum(1 for element in original_root.iter() if element.tag.endswith("image")) if original_root is not None else 0,
                            sum(1 for element in final_root.iter() if element.tag.endswith("image"))]
            if final_ids != original_ids:
                issues.append(make_issue("edit_id_preservation", "XML IDs or their document order changed during edit"))
            svg_path = out / (base + ".svg")
            svg_path.write_text(current, encoding="utf-8", newline="")
        except Exception as exc:
            issues.append(make_issue("edit_output_svg", f"edited SVG is not parseable: {type(exc).__name__}: {exc}"))
            svg_path = None
    audit.update({"original_source_id": source_id,
                  "original_path": str(original_path) if original_path else None,
                  "original_sha256": record.get("actual_sha256") if record else None,
                  "edited_sha256": digest(current) if current is not None and applied else None,
                  "target_element_ids": sorted(seen_targets),
                  "original_id_count": len(original_ids), "edited_id_count": len(final_ids),
                  "non_target_ids_preserved": final_ids == original_ids,
                  "non_target_bytes_preserved": bool(audit["operations"]) and all(item.get("non_target_bytes_preserved") is True for item in audit["operations"] if item.get("result") == "pass") and applied == len(audit["operations"]),
                  "applied_operations": applied, "declared_operations": len(operations),
                  "raster_image_count_before_after": image_counts})
    source_bad = any(item.get("verification", {}).get("result") != "pass" for item in evidence) or any(item.get("code", "").startswith("source_") for item in issues)
    verification.extend([
        {"check": "edit target IDs, reason quotes and original SHA-256", "result": "fail" if source_bad or any(item["code"] in ("edit_source", "edit_source_hash") for item in issues) else "pass",
         "evidence_items": len(evidence)},
        {"check": "exact edit preconditions and operations", "result": "pass" if applied == len(operations) and applied > 0 else "fail",
         "applied": applied, "declared": len(operations)},
        {"check": "non-target bytes and all original XML IDs preserved", "result": "pass" if audit["non_target_bytes_preserved"] and audit["non_target_ids_preserved"] else "fail",
         "original_ids": len(original_ids), "edited_ids": len(final_ids)},
        {"check": "edited SVG remains parseable with editable text and no added raster images", "result": "pass" if svg_path and image_counts[0] == image_counts[1] else "fail",
         "raster_image_count_before_after": image_counts},
    ])
    return {"svg_path": svg_path, "canvas": canvas, "sources": verifier.records, "evidence": evidence,
            "verification": verification, "issues": issues, "change_log": change_log, "audit": audit}
