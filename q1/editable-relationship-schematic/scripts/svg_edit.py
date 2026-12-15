#!/usr/bin/env python3
"""Conservative, source-preserving text edits for an existing editable SVG.

Only exact, identified text/tspan targets are supported.  The module never
infers scientific content, rewrites relation geometry, or accepts a quote for an
unrelated replacement string.  Non-target preservation is checked on the
namespace-aware XML DOM, not claimed from byte-for-byte serialization.
"""
from __future__ import annotations

import copy
import hashlib
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from diagram_engine import SourceVerifier, make_issue, sha256_file

SVG_NS = "http://www.w3.org/2000/svg"
EDIT_SCHEMA = "source-preserving-svg-edit/1.0"
ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.:-]*$")


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _parse_svg(path: Path) -> ET.Element:
    raw = path.read_bytes()
    if re.search(br"<!\s*(?:DOCTYPE|ENTITY)\b", raw, re.I):
        raise ValueError("DTD/entity declarations are not accepted in editable SVG input")
    # Retain namespace prefixes where legal; namespace URIs are the preservation
    # boundary even if a serializer must rename a reserved ns\d+ prefix.
    for _, (prefix, uri) in ET.iterparse(path, events=("start-ns",)):
        if not re.fullmatch(r"ns\d+", prefix):
            try:
                ET.register_namespace(prefix, uri)
            except ValueError:
                pass
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True, insert_pis=True))
    root = ET.parse(path, parser=parser).getroot()
    if root.tag != f"{{{SVG_NS}}}svg":
        raise ValueError("editable source root is not an SVG element")
    return root


def _masked_dom(root: ET.Element, target_ids: set[str]) -> bytes:
    """Serialize the full DOM with only approved target subtrees masked."""
    masked = copy.deepcopy(root)
    for element in masked.iter():
        if element.attrib.get("id") in target_ids:
            for child in list(element):
                element.remove(child)
            element.text = "__APPROVED_TEXT_TARGET__"
    return ET.tostring(masked, encoding="utf-8", short_empty_elements=True)


def _replace_text(element: ET.Element, new_text: str) -> None:
    children = list(element)
    if not children:
        element.text = new_text
        return
    if any(child.tag != f"{{{SVG_NS}}}tspan" or list(child) or child.attrib.get("id") for child in children):
        raise ValueError("only leaf text or unidentified, leaf tspan children can be replaced safely")
    first = children[0]
    for child in children[1:]:
        element.remove(child)
    element.text = None
    first.text = new_text
    first.tail = None


def _canvas(root: ET.Element) -> tuple[float, float]:
    view_box = root.attrib.get("viewBox")
    if isinstance(view_box, str):
        parts = view_box.replace(",", " ").split()
        if len(parts) == 4:
            try:
                width, height = float(parts[2]), float(parts[3])
                if width > 0 and height > 0:
                    return width, height
            except ValueError:
                pass
    values = []
    for key in ("width", "height"):
        match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)(?:px)?\s*", root.attrib.get(key, ""))
        if not match:
            raise ValueError("edited SVG needs a positive viewBox or numeric px width/height")
        values.append(float(match.group(1)))
    if min(values) <= 0:
        raise ValueError("edited SVG canvas dimensions must be positive")
    return values[0], values[1]


def apply_edit_plan(plan: dict[str, Any], case_dir: Path, plan_path: Path, out: Path) -> dict[str, Any]:
    """Validate every operation before changing anything; return honest partial state."""
    issues: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []
    audit: dict[str, Any] = {"schema": "source-preserving-svg-edit-audit/1.0", "operations": []}
    response: dict[str, Any] = {"issues": issues, "evidence": evidence, "sources": [], "checks": checks,
                                "audit": audit, "svg_written": False, "canvas": None}
    if plan.get("schema_version") != EDIT_SCHEMA:
        issues.append(make_issue("edit_schema", f"schema_version must be {EDIT_SCHEMA!r}"))
    if plan.get("domain") != "q1":
        issues.append(make_issue("edit_domain", "source-preserving edit plan domain must be 'q1'"))
    operations = plan.get("operations")
    if not isinstance(operations, list) or not operations:
        issues.append(make_issue("edit_operations", "operations must be a non-empty array"))
        operations = []
    verifier = SourceVerifier(plan, case_dir, plan_path)
    issues.extend(verifier.issues)
    response["sources"] = verifier.records
    original_id = plan.get("original_source_id")
    if not isinstance(original_id, str) or original_id not in verifier.registry:
        issues.append(make_issue("edit_original_source", "original_source_id must name a registered original SVG"))
        return response
    original = next(item for item in verifier.records if item["source_id"] == original_id)
    if not original.get("readable"):
        issues.append(make_issue("edit_original_unreadable", "original SVG is not readable", original_id))
        return response
    declared_hash = original.get("declared_sha256")
    if not isinstance(declared_hash, str) or declared_hash.lower() != original.get("actual_sha256"):
        issues.append(make_issue("edit_original_hash", "original SVG declared/actual SHA-256 mismatch", original_id))
    original_path = Path(original["resolved_path"])
    if original_path.suffix.lower() != ".svg":
        issues.append(make_issue("edit_original_type", "original_source_id must reference an .svg file", original_id))
        return response
    try:
        root = _parse_svg(original_path)
        response["canvas"] = _canvas(root)
    except Exception as exc:
        issues.append(make_issue("edit_original_parse", f"original SVG cannot be safely parsed: {type(exc).__name__}: {exc}", original_id))
        return response
    shutil.copyfile(original_path, out / "original.svg")
    response["original_copy"] = "original.svg"
    ids = [element.attrib["id"] for element in root.iter() if element.attrib.get("id")]
    duplicates = sorted({value for value in ids if ids.count(value) > 1})
    if duplicates:
        issues.append(make_issue("edit_duplicate_source_id", "original SVG contains duplicate XML IDs", original_id,
                                 duplicates=duplicates))
    elements = {element.attrib.get("id"): element for element in root.iter() if element.attrib.get("id")}
    target_ids: set[str] = set()
    operation_ids: set[str] = set()
    prepared: list[dict[str, Any]] = []
    for index, operation in enumerate(operations):
        op_id = operation.get("id") if isinstance(operation, dict) else None
        if not isinstance(operation, dict) or not isinstance(op_id, str) or not ID_RE.fullmatch(op_id):
            issues.append(make_issue("edit_operation_id", f"operations[{index}] needs a stable XML-safe id"))
            continue
        if op_id in operation_ids:
            issues.append(make_issue("edit_operation_id", f"duplicate operation id {op_id!r}", op_id))
            continue
        operation_ids.add(op_id)
        target_id = operation.get("target_element_id")
        old_text, new_text = operation.get("old_text"), operation.get("new_text")
        if not isinstance(target_id, str) or not target_id or target_id not in elements:
            issues.append(make_issue("edit_target_missing", f"target_element_id {target_id!r} does not exist in original SVG", op_id))
            continue
        if target_id in target_ids:
            issues.append(make_issue("edit_target_duplicate", "multiple operations for one target are not accepted", op_id))
            continue
        target_ids.add(target_id)
        target_record, target_issues = verifier.evidence(op_id + ":target", "edit_target", f"original SVG element {target_id}",
            {"source_id": original_id, "type": "editable_source", "element_id": target_id})
        evidence.append(target_record)
        issues.extend(target_issues)
        instruction_record, instruction_issues = verifier.evidence(op_id, "edit_operation", new_text if isinstance(new_text, str) else "",
                                                                   operation.get("source"))
        evidence.append(instruction_record)
        issues.extend(instruction_issues)
        if not isinstance(old_text, str) or not old_text or not isinstance(new_text, str) or not new_text or old_text == new_text:
            issues.append(make_issue("edit_text_fields", "old_text and new_text must be distinct non-empty strings", op_id))
            continue
        target = elements[target_id]
        if target.tag not in (f"{{{SVG_NS}}}text", f"{{{SVG_NS}}}tspan"):
            issues.append(make_issue("edit_target_type", "only SVG text/tspan targets are supported", op_id))
            continue
        actual_old = "".join(target.itertext())
        if actual_old != old_text:
            issues.append(make_issue("edit_old_text_mismatch", "old_text precondition does not exactly match target itertext", op_id,
                                     expected=old_text, actual=actual_old))
            continue
        children = list(target)
        if children and any(child.tag != f"{{{SVG_NS}}}tspan" or list(child) or child.attrib.get("id") for child in children):
            issues.append(make_issue("edit_unsupported_tspans", "target has nested/identified children; refusing unsafe text rewrite", op_id))
            continue
        prepared.append({"operation": operation, "target": target, "old": old_text, "new": new_text})
    source_bad = [item for item in evidence if item.get("verification", {}).get("result") != "pass"]
    source_fail = any(item.get("verification", {}).get("result") == "fail" for item in source_bad)
    checks.append({"check": "edit source quotes/cells, original hash and target IDs", 
                   "result": "fail" if source_fail or any(item["severity"] == "fail" for item in issues) else "needs_review" if source_bad or issues else "pass",
                   "evidence_items": len(evidence)})
    precondition_issues = [item for item in issues if item["code"].startswith("edit_")]
    checks.append({"check": "all edit operations validated before mutation", "result": "fail" if any(item["severity"] == "fail" for item in precondition_issues) else "needs_review" if precondition_issues else "pass",
                   "operations_declared": len(operations), "operations_prepared": len(prepared),
                   "issues": precondition_issues})
    blocking = [item for item in issues if item.get("severity") in ("fail", "needs_review")]
    if blocking or len(prepared) != len(operations):
        response["case_status"] = "blocked"
        return response
    before_masked = _masked_dom(root, target_ids)
    before_non_target_ids = [value for value in ids if value not in target_ids]
    working = copy.deepcopy(root)
    working_elements = {element.attrib.get("id"): element for element in working.iter() if element.attrib.get("id")}
    for item in prepared:
        operation = item["operation"]
        target = working_elements[item["operation"]["target_element_id"]]
        _replace_text(target, item["new"])
        if "".join(target.itertext()) != item["new"]:
            raise ValueError(f"edited target {operation['target_element_id']!r} failed text postcondition")
        audit["operations"].append({"id": operation["id"], "target_element_id": operation["target_element_id"],
                                    "old_text": item["old"], "new_text": item["new"],
                                    "source": copy.deepcopy(operation["source"])})
    after_masked = _masked_dom(working, target_ids)
    after_ids = [element.attrib["id"] for element in working.iter() if element.attrib.get("id")]
    after_non_target_ids = [value for value in after_ids if value not in target_ids]
    preserved = before_masked == after_masked and before_non_target_ids == after_non_target_ids
    audit.update({"original_file": "original.svg", "edited_file": "figure.svg",
                  "original_sha256": sha256_file(original_path),
                  "non_target_dom_before_sha256": _digest(before_masked),
                  "non_target_dom_after_sha256": _digest(after_masked),
                  "non_target_dom_equal": preserved, "non_target_id_count": len(before_non_target_ids),
                  "method": "namespace-aware XML DOM comparison with only approved target subtrees masked; comments/PIs retained; not a byte-identity claim"})
    checks.append({"check": "non-target XML DOM and ordered IDs preserved", "result": "pass" if preserved else "fail",
                   "non_target_id_count": len(before_non_target_ids),
                   "before_sha256": audit["non_target_dom_before_sha256"], "after_sha256": audit["non_target_dom_after_sha256"]})
    if not preserved:
        issues.append(make_issue("edit_non_target_drift", "non-target XML DOM changed during edit"))
        response["case_status"] = "blocked"
        return response
    svg = '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(working, encoding="unicode", short_empty_elements=True) + "\n"
    (out / "figure.svg").write_text(svg, encoding="utf-8", newline="\n")
    reparsed = _parse_svg(out / "figure.svg")
    reparsed_elements = {element.attrib.get("id"): element for element in reparsed.iter() if element.attrib.get("id")}
    text_ok = all("".join(reparsed_elements[item["operation"]["target_element_id"]].itertext()) == item["new"] for item in prepared)
    checks.append({"check": "edited SVG reparses with exact editable text postconditions", "result": "pass" if text_ok else "fail",
                   "operations": len(prepared)})
    if not text_ok:
        issues.append(make_issue("edit_text_postcondition", "serialized SVG failed an editable text postcondition"))
    audit["edited_sha256"] = sha256_file(out / "figure.svg")
    response["svg_written"] = True
    response["case_status"] = "incomplete"
    return response
