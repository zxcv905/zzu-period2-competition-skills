#!/usr/bin/env python3
"""Run exactly one Agent-specified source-constrained diagram case.

Required invocation:
  python3 /skills/weekly-skill/scripts/run_case.py --case /input/case.json \
    --task /input/task.md --out /app/output --spec /app/work/graph.json

No scientific graph is generated when --spec is absent.  result.json is written
early and on exceptions.  Contract projection is a pure view; canonical typed
state remains in run_state.json even when a contract declares string fields.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from diagram_engine import (
    SCHEMA_VERSION, analyze_spec, edge_markers, make_issue, render_svg, sha256_file,
)
from svg_edit import apply_svg_edit

FIXED_LIST_FIELDS = ("evidence", "verification", "change_log", "missing_information", "uncertainty", "sources", "issues")


class CaseFailure(Exception):
    pass


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    temporary.replace(path)


def initial_result(case_id: Any, status: str = "incomplete") -> dict[str, Any]:
    return {
        "case_id": case_id,
        "parse": {"status": "partial", "notes": ["run initialized; source/geometry/export validation is not complete"]},
        "case_status": status,
        "artifact": {"editable_source": None, "exports": [], "preview": None},
        "sources": [], "evidence": [], "verification": [],
        "change_log": [], "missing_information": [], "uncertainty": [], "issues": [],
    }


def contract_description(case: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    contract = case.get("output_contract", case.get("contract"))
    if contract is None:
        return {}, "case.json has no output_contract; fixed audit fields were written but case-specific fields cannot be verified"
    if isinstance(contract, list):
        fields: dict[str, Any] = {}
        for item in contract:
            if isinstance(item, str):
                fields[item] = ""
            elif isinstance(item, dict) and isinstance(item.get("name", item.get("key")), str):
                fields[item.get("name", item.get("key"))] = item
        return fields, None if fields else "output_contract list has no recognizable field names"
    if not isinstance(contract, dict):
        return {}, "output_contract is neither an object nor a list"
    if isinstance(contract.get("properties"), dict):
        return dict(contract["properties"]), None
    if isinstance(contract.get("fields"), (dict, list)):
        fields_value = contract["fields"]
        if isinstance(fields_value, dict):
            return dict(fields_value), None
        return contract_description({"output_contract": fields_value})
    if isinstance(contract.get("required"), list) and set(contract) <= {"required", "description", "version", "type"}:
        return {str(key): "" for key in contract["required"]}, None
    # A plain output_contract is a field map, even when a legitimate output is
    # named "type", "description", "version" or "required". Only the explicit
    # JSON-Schema forms above are metadata containers.
    return dict(contract), None


def expected_kind(prototype: Any) -> str | None:
    if isinstance(prototype, dict) and "type" in prototype:
        schema_type = prototype["type"]
        if isinstance(schema_type, list):
            return "union:" + ",".join(map(str, schema_type))
        return {"string": "string", "array": "array", "object": "object", "boolean": "boolean",
                "number": "number", "integer": "integer", "null": "null"}.get(schema_type, "unknown")
    if isinstance(prototype, str):
        return "string"
    if isinstance(prototype, list):
        return "array"
    if isinstance(prototype, dict):
        return "object"
    if isinstance(prototype, bool):
        return "boolean"
    if isinstance(prototype, int):
        return "integer"
    if isinstance(prototype, float):
        return "number"
    return None if prototype is None else "unknown"


def accepts_type(value: Any, prototype: Any) -> bool:
    kind = expected_kind(prototype)
    if kind is None:
        return True
    if kind.startswith("union:"):
        return any(accepts_type(value, {"type": item}) for item in kind[6:].split(","))
    checks = {
        "string": lambda: isinstance(value, str),
        "array": lambda: isinstance(value, list),
        "object": lambda: isinstance(value, dict),
        "boolean": lambda: isinstance(value, bool),
        "number": lambda: isinstance(value, (int, float)) and not isinstance(value, bool),
        "integer": lambda: isinstance(value, int) and not isinstance(value, bool),
        "null": lambda: value is None,
    }
    return checks.get(kind, lambda: False)()


def placeholder(prototype: Any) -> Any:
    return {"string": "", "array": [], "object": {}, "boolean": False,
            "number": None, "integer": None, "null": None}.get(expected_kind(prototype), None)


def contract_value(key: str, prototype: Any, canonical: dict[str, Any], context: dict[str, Any]) -> tuple[Any, bool]:
    normalized = re.sub(r"[^a-z0-9]", "", key.lower())
    artifact = canonical.get("artifact", {})
    graph = context.get("graph") if isinstance(context.get("graph"), dict) else {}
    analysis = context.get("analysis") if isinstance(context.get("analysis"), dict) else {}
    effective = analysis.get("effective_spec", graph) if isinstance(analysis.get("effective_spec", graph), dict) else graph
    base = context.get("base", "figure")
    values: dict[str, Any] = {
        "caseid": canonical.get("case_id"), "casestatus": canonical.get("case_status"), "status": canonical.get("case_status"),
        "parse": canonical.get("parse"), "artifact": artifact,
        "editablesource": artifact.get("editable_source"), "sourcefile": artifact.get("editable_source"),
        "svg": artifact.get("editable_source"), "exports": artifact.get("exports"), "exportfiles": artifact.get("exports"),
        "preview": artifact.get("preview"), "previewgray": artifact.get("preview_gray"),
        "pdf": f"{base}.pdf" if f"{base}.pdf" in artifact.get("exports", []) else None,
        "png": f"{base}.png" if f"{base}.png" in artifact.get("exports", []) else None,
        "sources": canonical.get("sources", []), "source": canonical.get("sources", []),
        "evidence": canonical.get("evidence", []), "verification": canonical.get("verification", []),
        "checks": canonical.get("verification", []), "changelog": canonical.get("change_log", []),
        "missinginformation": canonical.get("missing_information", []), "uncertainty": canonical.get("uncertainty", []),
        "issues": canonical.get("issues", []), "title": graph.get("title", {}).get("text") if isinstance(graph.get("title"), dict) else None,
        "graph": graph, "graphspec": graph, "layoutcheck": analysis, "domainchecks": analysis.get("domain_checks", []),
        "entities": effective.get("nodes", []), "entitylist": effective.get("nodes", []),
        "edges": effective.get("edges", []), "edgelist": effective.get("edges", []),
        "legendencoding": analysis.get("geometry", {}).get("legend", {}).get("mappings", []) if analysis.get("geometry", {}).get("legend") else [],
        "datamap": analysis.get("geometry", {}).get("legend", {}).get("mappings", []) if analysis.get("geometry", {}).get("legend") else [],
        "editaudit": context.get("edit_audit", {}),
    }
    if normalized not in values:
        return None, False
    value = copy.deepcopy(values[normalized])
    kind = expected_kind(prototype)
    if kind == "string" and value is not None and not isinstance(value, str):
        if normalized in ("graph", "graphspec") and graph:
            value = "graph.json"
        elif normalized == "layoutcheck" and analysis:
            value = "layout_check.json"
        elif normalized in ("entities", "entitylist"):
            value = "entities.json"
        elif normalized in ("edges", "edgelist"):
            value = "edges.json"
        elif normalized in ("legendencoding", "datamap"):
            value = "legend_encoding.json"
        elif normalized == "editaudit" and value:
            value = "edit_audit.json"
        else:
            value = json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else str(value)
    elif kind == "object" and isinstance(value, str) and normalized in ("editablesource", "sourcefile", "svg", "preview", "pdf", "png"):
        value = {"path": value}
    return value, True


def apply_contract(case: dict[str, Any], result: dict[str, Any], context: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, str]]]:
    fields, contract_error = contract_description(case)
    missing: list[dict[str, str]] = []
    if contract_error:
        missing.append({"field": "output_contract", "reason": contract_error})
    source_state = copy.deepcopy(result)
    for key, prototype in fields.items():
        # Every field reads the same canonical snapshot.  A previous string/list
        # projection in this loop must never affect artifact or missing-list lookups.
        value, known = contract_value(key, prototype, source_state, context)
        type_ok = accepts_type(value, prototype)
        if not type_ok:
            missing.append({"field": key, "reason": f"contract type mismatch: observed {type(value).__name__}; a verified value of the declared type is required"})
            value = placeholder(prototype)
        elif not known or value is None or (isinstance(value, str) and not value.strip() and expected_kind(prototype) == "string"):
            missing.append({"field": key, "reason": "no source-verified value was supplied for this output_contract field"})
            value = placeholder(prototype) if value is None else value
        result[key] = value
    return result, missing


def project_result(case: dict[str, Any], result: dict[str, Any], context: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, str]]]:
    """Pure output projection. Never change canonical field types in-place."""
    canonical = copy.deepcopy(result)
    probe, missing = apply_contract(case, copy.deepcopy(canonical), context)
    existing = canonical.get("missing_information", [])
    if not isinstance(existing, list):
        existing = []
    canonical["missing_information"] = copy.deepcopy(existing) + [copy.deepcopy(item) for item in missing if item not in existing]
    projected, _ = apply_contract(case, copy.deepcopy(canonical), context)
    return projected, canonical, missing


def save_results(out: Path, case: dict[str, Any], result: dict[str, Any], context: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, str]]]:
    projected, canonical, missing = project_result(case, result, context)
    write_json(out / "run_state.json", canonical)
    write_json(out / "result.json", projected)
    return projected, missing


def font_matches(requested: str | None = None) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    if not shutil.which("fc-list"):
        return [], []
    try:
        all_result = subprocess.run(["fc-list", "-f", "%{file}\t%{family}\n"], capture_output=True, text=True, timeout=20)
        zh_result = subprocess.run(["fc-list", ":lang=zh", "-f", "%{file}\t%{family}\n"], capture_output=True, text=True, timeout=20)
        def parse(raw: str) -> list[dict[str, str]]:
            rows = []
            for line in raw.splitlines():
                if "\t" in line:
                    path, families = line.split("\t", 1)
                    rows.append({"path": path, "families": families})
            return rows
        return parse(all_result.stdout), parse(zh_result.stdout)
    except Exception:
        return [], []


def discover_font(requested: str | None = None) -> dict[str, Any]:
    if os.environ.get("DIAGRAM_DISABLE_FONTS") == "1":
        return {"check": "font availability", "requested": requested, "selected": "DejaVu Sans", "path": None,
                "substitution": bool(requested), "cjk_font_detected": False, "result": "needs_review",
                "detail": "font discovery disabled/unavailable; glyph coverage and metrics need review"}
    all_fonts, cjk_fonts = font_matches(requested)
    if not shutil.which("fc-list"):
        return {"check": "font availability", "requested": requested, "selected": "DejaVu Sans", "path": None,
                "substitution": bool(requested), "cjk_font_detected": False, "result": "needs_review",
                "detail": "fc-list unavailable; no font claim was fabricated"}
    selected: dict[str, str] | None = None
    substituted = False
    if requested:
        needle = requested.casefold()
        selected = next((font for font in all_fonts if needle in [part.strip().casefold() for part in font["families"].split(",")]), None)
    if selected is None:
        substituted = bool(requested)
        preferred = ("Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Zen Hei", "Microsoft YaHei", "SimHei")
        for family in preferred:
            selected = next((font for font in cjk_fonts if family.casefold() in font["families"].casefold()), None)
            if selected:
                break
        if selected is None and cjk_fonts:
            selected = cjk_fonts[0]
        if selected is None:
            selected = next((font for font in all_fonts if "DejaVu Sans" in font["families"]), None)
    family = selected["families"].split(",")[0] if selected else "DejaVu Sans"
    path = selected["path"] if selected else None
    if requested and selected:
        exact_requested = requested.casefold() in [part.strip().casefold() for part in selected["families"].split(",")]
        substituted = not exact_requested
    review = substituted or not path or (bool(requested) and not all_fonts)
    return {"check": "font availability", "requested": requested, "selected": family, "path": path,
            "substitution": substituted, "cjk_font_detected": bool(cjk_fonts),
            "result": "needs_review" if review else "pass",
            "detail": ("requested font was not found; a discovered CJK fallback was used and must be reviewed" if substituted
                       else "font family and metric file selected from fc-list runtime registry" if path
                       else "no usable runtime font file was discovered")}


def parse_dpi(task: str, spec: dict[str, Any], config: dict[str, Any], cli: int | None) -> tuple[int, list[dict[str, Any]]]:
    issues: list[dict[str, Any]] = []
    canvas = spec.get("canvas", {}) if isinstance(spec.get("canvas"), dict) else {}
    base = cli if cli is not None else canvas.get("dpi", config.get("default_dpi", 200))
    if not isinstance(base, int) or isinstance(base, bool) or not 50 <= base <= 1200:
        issues.append(make_issue("dpi_invalid", "canvas.dpi/--dpi must be an integer in 50..1200", "canvas"))
        base = int(config.get("default_dpi", 200))
    match = re.search(r"(?:^|\D)(\d{2,4})\s*dpi(?:\D|$)", task, re.I)
    if match:
        required = int(match.group(1))
        if not 50 <= required <= 1200:
            issues.append(make_issue("dpi_invalid", "task-requested DPI is outside supported 50..1200"))
        elif required != base:
            issues.append(make_issue("dpi_conflict", f"graph/export DPI {base} conflicts with task-required {required}"))
    return base, issues


def run_command(command: list[str], timeout: int = 80) -> dict[str, Any]:
    try:
        process = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        return {"command": command, "returncode": process.returncode,
                "detail": (process.stdout + process.stderr).strip()[-1400:]}
    except Exception as exc:
        return {"command": command, "returncode": None, "detail": f"{type(exc).__name__}: {exc}"}


def inspect_pdf(pdf_path: Path) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    try:
        raw = pdf_path.read_bytes()
        valid = raw.startswith(b"%PDF-") and len(raw) > 500
        checks.append({"check": "PDF magic and non-empty payload", "result": "pass" if valid else "fail",
                       "bytes": len(raw), "magic": raw[:8].decode("latin1", "replace")})
    except Exception as exc:
        return [{"check": "PDF magic and non-empty payload", "result": "fail", "detail": str(exc)}]
    if shutil.which("pdfinfo"):
        info = run_command(["pdfinfo", str(pdf_path)], 20)
        page_match = re.search(r"^Pages:\s+(\d+)", info["detail"], re.M)
        pages = int(page_match.group(1)) if page_match else None
        checks.append({"check": "PDF opens and is single-page", "result": "pass" if info["returncode"] == 0 and pages == 1 else "fail",
                       "pages": pages, "detail": info["detail"][-1000:]})
    else:
        checks.append({"check": "PDF structural inspection", "result": "needs_review", "detail": "pdfinfo unavailable"})
    if os.environ.get("DIAGRAM_DISABLE_PDFFONTS") == "1" or not shutil.which("pdffonts"):
        checks.append({"check": "PDF font embedding", "result": "needs_review", "detail": "pdffonts unavailable; embedding cannot be certified"})
    else:
        info = run_command(["pdffonts", str(pdf_path)], 25)
        embedding = re.findall(r"\s+(yes|no)\s+(?:yes|no)\s+(?:yes|no)\s+\d+\s+\d+\s*$", info["detail"], re.M)
        passed = info["returncode"] == 0 and bool(embedding) and all(item == "yes" for item in embedding)
        checks.append({"check": "PDF font embedding", "result": "pass" if passed else "needs_review",
                       "fonts": embedding, "detail": "all pdffonts rows report embedded=yes" if passed else info["detail"]})
    return checks


def inspect_png(png_path: Path, canvas: tuple[float, float], dpi: int) -> list[dict[str, Any]]:
    try:
        raw = png_path.read_bytes()
        magic_ok = raw.startswith(b"\x89PNG\r\n\x1a\n")
        if len(raw) < 33:
            raise ValueError("PNG is truncated")
        width, height = struct.unpack(">II", raw[16:24])
        expected = (int(round(canvas[0] * dpi / 96.0)), int(round(canvas[1] * dpi / 96.0)))
        tolerances = [max(4, int(math.ceil(value * 0.002))) for value in expected]
        dimensions_ok = abs(width - expected[0]) <= tolerances[0] and abs(height - expected[1]) <= tolerances[1]
        ratio_ok = width > 0 and height > 0 and abs((width / height) - (canvas[0] / canvas[1])) <= 0.003
        passed = magic_ok and len(raw) > 500 and dimensions_ok and ratio_ok
        checks = [{"check": "PNG magic, non-empty payload and dimensions", "result": "pass" if passed else "fail",
                   "width": width, "height": height, "expected_at_dpi": list(expected), "dimension_tolerances_px": tolerances,
                   "dpi": dpi, "bytes": len(raw), "aspect_ratio_ok": ratio_ok,
                   "method": "PDF-point rounding tolerance max(4px,0.2%); actual pixels are never silently resized"}]
        try:
            from PIL import Image  # type: ignore
            with Image.open(png_path) as image:
                image.load()
                sample = image.convert("RGB")
                sample.thumbnail((300, 300))
                colors = sample.getcolors(maxcolors=300 * 300)
                nonblank = colors is None or len(colors) > 1
            checks.append({"check": "PNG pixel content is non-blank", "result": "pass" if nonblank else "fail",
                           "method": "Pillow decoded RGB color-count sample"})
        except ImportError:
            checks.append({"check": "PNG pixel content is non-blank", "result": "needs_review",
                           "detail": "Pillow unavailable; compressed IDAT presence alone cannot certify visible content"})
        return checks
    except Exception as exc:
        return [{"check": "PNG magic, non-empty payload and dimensions", "result": "fail", "detail": f"{type(exc).__name__}: {exc}"}]


def export_artifacts(svg_path: Path, out: Path, base: str, canvas: tuple[float, float], dpi: int) -> tuple[list[str], list[dict[str, Any]], dict[str, Any] | None]:
    pdf_path, png_path = out / f"{base}.pdf", out / f"{base}.png"
    checks: list[dict[str, Any]] = []
    exports: list[str] = []
    gray: dict[str, Any] | None = None
    if os.environ.get("DIAGRAM_DISABLE_EXPORT") == "1":
        return [], [{"check": "real PDF/PNG renderer availability", "result": "needs_review",
                     "detail": "no PDF renderer available (or explicitly disabled for synthetic fallback validation); editable SVG remains valid"}], None
    attempts: list[dict[str, Any]] = []
    rendered_pdf = False
    if shutil.which("libreoffice"):
        with tempfile.TemporaryDirectory(prefix="source-diagram-lo-") as profile:
            attempt = run_command(["libreoffice", f"-env:UserInstallation={Path(profile).as_uri()}", "--headless",
                                   "--convert-to", "pdf", "--outdir", str(out), str(svg_path)], 85)
            attempts.append({"renderer": "libreoffice", **attempt})
            rendered_pdf = attempt["returncode"] == 0 and pdf_path.is_file() and pdf_path.read_bytes()[:5] == b"%PDF-"
    else:
        attempts.append({"renderer": "libreoffice", "returncode": None, "detail": "executable unavailable"})
    if not rendered_pdf:
        try:
            import cairosvg  # type: ignore
            cairosvg.svg2pdf(url=str(svg_path), write_to=str(pdf_path), dpi=dpi)
            rendered_pdf = pdf_path.is_file() and pdf_path.read_bytes()[:5] == b"%PDF-"
            attempts.append({"renderer": "cairosvg", "returncode": 0 if rendered_pdf else 1, "detail": "optional Python backend"})
        except Exception as exc:
            attempts.append({"renderer": "cairosvg", "returncode": None, "detail": f"{type(exc).__name__}: {exc}"})
    if rendered_pdf:
        checks.append({"check": "editable SVG to real PDF export", "result": "pass", "renderer": "libreoffice" if attempts[0]["returncode"] == 0 else "cairosvg",
                       "attempts": attempts})
        checks.extend(inspect_pdf(pdf_path))
        exports.append(pdf_path.name)
    else:
        checks.append({"check": "editable SVG to real PDF export", "result": "needs_review", "attempts": attempts,
                       "detail": "no verified PDF backend succeeded; SVG and provenance remain available"})
        return exports, checks, gray
    rendered_png = False
    raster_attempts: list[dict[str, Any]] = []
    if shutil.which("pdftoppm"):
        attempt = run_command(["pdftoppm", "-singlefile", "-r", str(dpi), "-png", str(pdf_path), str(out / base)], 85)
        raster_attempts.append({"renderer": "pdftoppm", **attempt})
        rendered_png = attempt["returncode"] == 0 and png_path.is_file() and png_path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    else:
        raster_attempts.append({"renderer": "pdftoppm", "returncode": None, "detail": "executable unavailable"})
    if not rendered_png:
        try:
            import cairosvg  # type: ignore
            cairosvg.svg2png(url=str(svg_path), write_to=str(png_path), dpi=dpi,
                             output_width=int(round(canvas[0] * dpi / 96.0)), output_height=int(round(canvas[1] * dpi / 96.0)))
            rendered_png = png_path.is_file() and png_path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
            raster_attempts.append({"renderer": "cairosvg", "returncode": 0 if rendered_png else 1, "detail": "optional direct raster fallback"})
        except Exception as exc:
            raster_attempts.append({"renderer": "cairosvg", "returncode": None, "detail": f"{type(exc).__name__}: {exc}"})
    if rendered_png:
        checks.append({"check": "real PNG raster export", "result": "pass", "attempts": raster_attempts, "dpi": dpi})
        png_checks = inspect_png(png_path, canvas, dpi)
        checks.extend(png_checks)
        if all(item["result"] == "pass" for item in png_checks):
            exports.append(png_path.name)
        if base == "graphical_abstract":
            try:
                from PIL import Image  # type: ignore
                gray_path = out / "preview_gray.png"
                with Image.open(png_path) as image:
                    image.convert("L").save(gray_path)
                if gray_path.is_file() and gray_path.stat().st_size > 500:
                    gray = {"preview_gray": gray_path.name}
                    exports.append(gray_path.name)
                    checks.append({"check": "Q5 grayscale preview generated", "result": "pass", "file": gray_path.name,
                                   "scope": "real grayscale preview, not an automatic scientific contrast certification"})
            except Exception as exc:
                checks.append({"check": "Q5 grayscale preview generated", "result": "needs_review", "detail": f"{type(exc).__name__}: {exc}"})
    else:
        checks.append({"check": "real PNG raster export", "result": "needs_review", "attempts": raster_attempts,
                       "detail": "PDF exists but no verified PNG renderer succeeded"})
    return exports, checks, gray


GEOMETRY_CODES = {
    "canvas_size", "canvas_bounds", "region_size", "region_overlap", "parent_reference", "parent_containment", "parent_cycle",
    "node_shape", "node_size", "node_overlap", "dangling_edge", "self_edge", "unknown_relation", "edge_direction", "relation_direction",
    "edge_route", "edge_waypoints", "interface_reference", "endpoint_boundary", "degenerate_edge", "waypoint_inside_node",
    "cross_region_flag", "edge_crosses_node", "edge_crossing", "legend_collision", "text_overflow", "membrane_span_geometry",
}
LEGEND_CODES = {"legend_type", "legend_items_type", "legend_item_type", "legend_missing", "legend_mapping", "legend_duplicate", "legend_unused", "legend_missing_category", "legend_inconsistent_encoding"}
EDITABILITY_CODES = {"duplicate_id", "invalid_id"}


def verification_for_analysis(analysis: dict[str, Any]) -> list[dict[str, Any]]:
    issues = analysis.get("issues", [])
    geometry = [item for item in issues if item["code"] in GEOMETRY_CODES]
    legend = [item for item in issues if item["code"] in LEGEND_CODES]
    identity = [item for item in issues if item["code"] in EDITABILITY_CODES]
    source_issue_codes = {item["code"] for item in issues} - GEOMETRY_CODES - LEGEND_CODES - EDITABILITY_CODES
    domain_codes = {code for code in source_issue_codes if code.startswith(("q1_", "q3_", "q4_", "q5_", "domain_"))}
    source_issue_codes -= domain_codes
    source_evidence = analysis.get("evidence", [])
    source_bad = [item for item in source_evidence if item.get("verification", {}).get("result") != "pass"]
    checks = [
        {"check": "source locators, exact evidence strings, pages/cells and SHA-256", "result": "fail" if any(item["severity"] == "fail" and item["code"] in source_issue_codes for item in issues) or any(item.get("verification", {}).get("result") == "fail" for item in source_bad) else "needs_review" if source_bad or any(item["severity"] == "needs_review" and item["code"] in source_issue_codes for item in issues) else "pass",
         "issue_count": len([item for item in issues if item["code"] in source_issue_codes]), "evidence_items": len(source_evidence),
         "issues": [item for item in issues if item["code"] in source_issue_codes]},
        {"check": "stable unique IDs and endpoint references", "result": "fail" if identity or any(item["code"] == "dangling_edge" for item in issues) else "pass", "issues": identity + [item for item in issues if item["code"] == "dangling_edge"]},
        {"check": "canvas/parent/node/edge/path/text geometry", "result": "fail" if geometry else "pass", "issues": geometry,
         "method": "analytic boundary ray intersections; segment/shape and segment/segment collision; font-metric text estimate"},
        {"check": "legend exact node-category and edge-kind coverage plus collision checks", "result": "fail" if legend else "pass", "issues": legend,
         "mappings": analysis.get("geometry", {}).get("legend", {}).get("mappings", []) if analysis.get("geometry", {}).get("legend") else []},
    ]
    checks.extend(analysis.get("domain_checks", []))
    checks.append({"check": "scientific semantic scope", "result": "info",
                   "detail": "No relation was inferred from labels and no statistic was calculated. Entity truth, biological/apparatus semantics and panel conclusions remain the case Agent's source-based judgments; mechanical pass is not an LLM scientific judgment."})
    return checks


def inspect_svg(svg_path: Path, spec: dict[str, Any], analysis: dict[str, Any]) -> list[dict[str, Any]]:
    ns = {"s": "http://www.w3.org/2000/svg"}
    try:
        effective = analysis.get("effective_spec", spec)
        root = ET.parse(svg_path).getroot()
        ids = [element.attrib["id"] for element in root.iter() if "id" in element.attrib]
        duplicates = sorted({value for value in ids if ids.count(value) > 1})
        elements = {element.attrib.get("id"): element for element in root.iter() if element.attrib.get("id")}
        expected_layers = {"layer-regions", "layer-nodes", "layer-edges", "layer-labels", "layer-legend"}
        actual_layers = {element.attrib.get("id") for element in root.findall("s:g", ns)}
        layers_ok = expected_layers <= actual_layers
        images = [element.attrib.get("id") for element in root.iter("{http://www.w3.org/2000/svg}image")]
        text_ids = {element.attrib.get("id"): element for element in root.iter("{http://www.w3.org/2000/svg}text")}
        text_ok = True
        text_details = []
        for node in effective.get("nodes", []):
            if not isinstance(node, dict):
                continue
            nid = str(node.get("id"))
            element = text_ids.get("text:" + nid)
            value = "" if element is None else "".join(element.itertext())
            expected = str(node.get("label", "")).replace("\n", "")
            if element is None or value != expected:
                text_ok = False
                text_details.append({"node": nid, "expected": expected, "actual": value})
        path_ok = True
        path_details = []
        paths = {element.attrib.get("id"): element for element in root.iter("{http://www.w3.org/2000/svg}path")}
        edge_geometries = analysis.get("geometry", {}).get("edges", {})
        for eid, geometry in edge_geometries.items():
            element = paths.get(eid)
            actual = element.attrib.get("d") if element is not None else None
            if actual != geometry["d"]:
                path_ok = False
                path_details.append({"edge": eid, "expected": geometry["d"], "actual": actual})
        semantic_ok = True
        semantic_details: list[dict[str, Any]] = []
        for edge in effective.get("edges", []):
            eid = str(edge.get("id"))
            if eid not in edge_geometries:
                continue
            element = paths.get(eid)
            if element is None:
                semantic_ok = False
                semantic_details.append({"edge": eid, "error": "missing path"})
                continue
            expected_markers = dict(re.findall(r"(marker-(?:start|end))=\"([^\"]+)\"", edge_markers(edge)))
            actual_markers = {key: value for key, value in element.attrib.items() if key in ("marker-start", "marker-end")}
            expected_semantics = {"data-src": str(edge.get("src")), "data-dst": str(edge.get("dst")),
                                  "data-kind": str(edge.get("kind")), "data-direction": str(edge.get("direction"))}
            actual_semantics = {key: element.attrib.get(key) for key in expected_semantics}
            if expected_markers != actual_markers or expected_semantics != actual_semantics:
                semantic_ok = False
                semantic_details.append({"edge": eid, "expected_markers": expected_markers, "actual_markers": actual_markers,
                                         "expected_semantics": expected_semantics, "actual_semantics": actual_semantics})
            if "stroke_width" in edge:
                try:
                    width_ok = math.isclose(float(element.attrib.get("stroke-width", "nan")), float(edge["stroke_width"]), abs_tol=1e-4)
                except (TypeError, ValueError):
                    width_ok = False
                if not width_ok:
                    semantic_ok = False
                    semantic_details.append({"edge": eid, "error": "computed stroke width mismatch",
                                             "expected": edge["stroke_width"], "actual": element.attrib.get("stroke-width")})
        for node in effective.get("nodes", []):
            nid = str(node.get("id"))
            element = elements.get(nid)
            if element is None:
                semantic_ok = False
                semantic_details.append({"node": nid, "error": "missing shape"})
                continue
            expected_style = {"fill": str(node.get("fill", "#edf3f8")), "stroke": str(node.get("stroke", "#334e68")),
                              "data-entity-id": str(node.get("entity_id")), "data-entity-type": str(node.get("entity_type"))}
            actual_style = {key: element.attrib.get(key) for key in expected_style}
            if expected_style != actual_style:
                semantic_ok = False
                semantic_details.append({"node": nid, "expected_style": expected_style, "actual_style": actual_style})
            if node.get("membrane_span") is True and element.attrib.get("data-membrane-span") != "true":
                semantic_ok = False
                semantic_details.append({"node": nid, "error": "membrane-span marker missing"})
            if "size" in node.get("_encoded_channels", []):
                try:
                    if element.tag.endswith("ellipse"):
                        actual_size = [2 * float(element.attrib["rx"]), 2 * float(element.attrib["ry"])]
                        actual_center = [float(element.attrib["cx"]), float(element.attrib["cy"])]
                    else:
                        actual_size = [float(element.attrib["width"]), float(element.attrib["height"])]
                        actual_center = [float(element.attrib["x"]) + actual_size[0] / 2, float(element.attrib["y"]) + actual_size[1] / 2]
                    expected_center = [node.get("x", 0) + node.get("width", 0) / 2, node.get("y", 0) + node.get("height", 0) / 2]
                    size_ok = all(math.isclose(a, b, abs_tol=1e-4) for a, b in zip(actual_size, [node["width"], node["height"]]))
                    center_ok = all(math.isclose(a, b, abs_tol=1e-4) for a, b in zip(actual_center, expected_center))
                except (KeyError, TypeError, ValueError):
                    size_ok = center_ok = False
                if not size_ok or not center_ok:
                    semantic_ok = False
                    semantic_details.append({"node": nid, "error": "computed size/center mismatch"})
        legend_details: list[dict[str, Any]] = []
        mappings = analysis.get("geometry", {}).get("legend", {}).get("mappings", []) if analysis.get("geometry", {}).get("legend") else []
        for mapping in mappings:
            iid = mapping.get("legend_item_id")
            if mapping.get("generated") is not True or iid not in elements or "text:" + str(iid) not in text_ids:
                legend_details.append({"legend_item": iid, "error": "generated graphic or editable label missing"})
                continue
            if mapping.get("element_type") == "data":
                channel = mapping.get("channel")
                value_range = mapping.get("range", [])
                if channel == "fill":
                    for suffix, expected in zip(("low", "high"), value_range):
                        actual = elements.get(str(iid) + ":" + suffix)
                        if actual is None or actual.attrib.get("fill") != expected:
                            legend_details.append({"legend_item": iid, "sample": suffix, "expected_fill": expected,
                                                   "actual_fill": None if actual is None else actual.attrib.get("fill")})
                elif channel == "stroke_width":
                    for suffix, expected in zip(("low", "high"), value_range):
                        actual = elements.get(str(iid) + ":" + suffix)
                        try:
                            width_ok = actual is not None and math.isclose(float(actual.attrib["stroke-width"]), float(expected), abs_tol=1e-4)
                        except (KeyError, TypeError, ValueError):
                            width_ok = False
                        if not width_ok:
                            legend_details.append({"legend_item": iid, "sample": suffix, "expected_width": expected})
        return [
            {"check": "editable SVG XML, unique IDs, five semantic layers and no raster image", "result": "pass" if not duplicates and layers_ok and not images else "fail",
             "duplicate_ids": duplicates, "layers": sorted(value for value in actual_layers if value), "raster_images": images},
            {"check": "SVG node labels remain unsplit editable text/tspans", "result": "pass" if text_ok else "fail",
             "editable_text_elements": len(text_ids), "issues": text_details},
            {"check": "SVG path d coordinates equal verified edge geometry", "result": "pass" if path_ok else "fail", "issues": path_details},
            {"check": "SVG biological endpoints, glyphs, entity IDs and computed styles match graph", "result": "pass" if semantic_ok else "fail",
             "issues": semantic_details},
            {"check": "SVG legend rows and quantitative samples are generated from encoding audit", "result": "pass" if not legend_details else "fail",
             "generated_rows": len(mappings), "issues": legend_details},
        ]
    except Exception as exc:
        return [{"check": "editable SVG XML parse", "result": "fail", "detail": f"{type(exc).__name__}: {exc}"}]


def write_domain_intermediates(out: Path, domain: str, spec: dict[str, Any], analysis: dict[str, Any]) -> None:
    nodes = spec.get("nodes", [])
    edges = spec.get("edges", [])
    regions = spec.get("regions", [])
    if domain == "q1":
        write_json(out / "entities.json", nodes)
        write_json(out / "relations.json", edges)
    elif domain == "q3":
        effective = analysis.get("effective_spec", spec)
        public_nodes = [{key: value for key, value in node.items() if not key.startswith("_")} for node in effective.get("nodes", [])]
        public_edges = [{key: value for key, value in edge.items() if not key.startswith("_")} for edge in effective.get("edges", [])]
        write_json(out / "entities.json", public_nodes)
        write_json(out / "edges.json", public_edges)
        write_json(out / "legend_encoding.json", analysis.get("geometry", {}).get("legend", {}).get("mappings", []) if analysis.get("geometry", {}).get("legend") else [])
    elif domain == "q4":
        write_json(out / "parts.json", [node for node in nodes if node.get("entity_type") == "part"])
        write_json(out / "pipes.json", [edge for edge in edges if edge.get("kind") in ("flow", "transport")])
        write_json(out / "steps.json", sorted((node for node in nodes if node.get("entity_type") == "step"), key=lambda node: node.get("step_no", 0)))
    elif domain == "q5":
        write_json(out / "panels.json", sorted((region for region in regions if region.get("panel_role")), key=lambda region: region.get("reading_order", 99)))
        write_json(out / "encodings.json", analysis.get("geometry", {}).get("legend", {}).get("mappings", []) if analysis.get("geometry", {}).get("legend") else [])


def run_edit_workflow(args: argparse.Namespace, case: dict[str, Any], result: dict[str, Any], context: dict[str, Any],
                      graph: dict[str, Any], case_path: Path, spec_path: Path, task: str, out: Path,
                      base: str, config: dict[str, Any]) -> int:
    requested_font = args.font if args.font is not None else graph.get("font_family")
    font = discover_font(requested_font)
    if re.search(r"[\u3400-\u9fff]", json.dumps(graph, ensure_ascii=False)) and not font.get("cjk_font_detected"):
        font["result"] = "needs_review"
        font["detail"] += "; CJK edit labels are present but no CJK font was detected"
    edited = apply_svg_edit(graph, case_path.parent, spec_path, out, base)
    context["analysis"] = {"edit_audit": edited["audit"]}
    context["edit_audit"] = edited["audit"]
    write_json(out / "layout_check.json", context["analysis"])
    write_json(out / "edit_audit.json", edited["audit"])
    result["sources"] = edited["sources"]
    result["evidence"] = edited["evidence"]
    result["verification"] = [font, *edited["verification"]]
    result["issues"] = copy.deepcopy(edited["issues"])
    result["change_log"].extend(edited["change_log"])
    result["uncertainty"] = [{"issue": "Exact text replacement does not certify unchanged scientific meaning or layout aesthetics.",
                              "action": "The case Agent must inspect the edited preview and preserve any unresolved scientific ambiguity."}]
    if font.get("result") == "needs_review":
        result["issues"].append(make_issue("font_review", font.get("detail", "font needs review"), "font", "needs_review"))
    if font.get("substitution"):
        result["change_log"].append({"file": base + ".svg", "change": f"export font fallback {requested_font!r} to {font.get('selected')!r}",
                                     "reason": "requested font unavailable; original SVG bytes outside the edit target were not rewritten"})
    svg_path = edited.get("svg_path")
    if svg_path:
        result["artifact"]["editable_source"] = svg_path.name
    save_results(out, case, result, context)
    dpi, dpi_issues = parse_dpi(task, graph, config, args.dpi)
    result["issues"].extend(dpi_issues)
    hard_failures = [item for item in result["issues"] if item.get("severity") == "fail"]
    if hard_failures or not svg_path or not edited.get("canvas"):
        if svg_path:
            result["verification"].append({"check": "PDF/PNG exports deferred until exact edit validation passes", "result": "needs_review",
                                           "blocking_issue_count": len(hard_failures)})
            result["issues"].append(make_issue("export_deferred", "real exports deferred because edit/source checks failed", base, "needs_review"))
    else:
        exports, export_checks, _ = export_artifacts(svg_path, out, base, edited["canvas"], dpi)
        result["artifact"]["exports"] = exports
        result["artifact"]["preview"] = base + ".png" if base + ".png" in exports else base + ".pdf" if base + ".pdf" in exports else None
        result["verification"].extend(export_checks)
        for check in export_checks:
            if check["result"] in ("fail", "needs_review"):
                result["issues"].append(make_issue("export_review", check["check"], check.get("file"), check["result"],
                                                    detail={key: value for key, value in check.items() if key not in ("check", "result")}))
        result["change_log"].append({"file": base + ".pdf/" + base + ".png", "change": "exported the byte-preserved edited SVG and inspected real outputs",
                                     "reason": f"raster DPI={dpi}; verified exports={exports}"})
    _, missing = save_results(out, case, result, context)
    blocking = [item for item in result["issues"] if item.get("severity") in ("fail", "needs_review")]
    blocking_checks = [item for item in result["verification"] if item.get("result") in ("fail", "needs_review")]
    preview_name = str(result["artifact"].get("preview") or "")
    has_real_preview = bool(preview_name.endswith(".png") and (out / preview_name).is_file())
    complete = not missing and not blocking and not blocking_checks and has_real_preview and bool(svg_path)
    result["case_status"] = "complete" if complete else "blocked" if not svg_path or (missing and has_real_preview) else "incomplete"
    result["parse"]["notes"].append(f"case_status={result['case_status']}; edit_operations={edited['audit'].get('applied_operations')}; unresolved_contract_fields={len(missing)}")
    save_results(out, case, result, context)
    print(json.dumps({"status": result["case_status"], "case_id": result.get("case_id"), "mode": "source_preserving_svg_edit",
                      "edit_operations": edited["audit"].get("applied_operations"), "exports": result["artifact"]["exports"],
                      "issues": len(blocking), "result": str(out / "result.json")}, ensure_ascii=False))
    return 0 if complete else 2 if result["case_status"] == "blocked" else 3


def load_case(path: Path) -> dict[str, Any]:
    case = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(case, dict):
        raise CaseFailure("case.json root must be an object")
    return case


def run(args: argparse.Namespace) -> int:
    case_path = Path(args.case).resolve()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    try:
        case = load_case(case_path)
    except Exception as exc:
        result = initial_result(None, "blocked")
        result["parse"] = {"status": "failed", "notes": [f"case.json: {type(exc).__name__}: {exc}"]}
        result["missing_information"] = [{"field": "case.json", "reason": "input is missing, unreadable or not a JSON object"}]
        write_json(out / "run_state.json", result)
        write_json(out / "result.json", result)
        print(json.dumps({"status": "blocked", "reason": "case.json unreadable", "result": str(out / "result.json")}, ensure_ascii=False))
        return 2
    case_id = case.get("case_id", case.get("id"))
    result = initial_result(case_id)
    graph: dict[str, Any] = {}
    analysis: dict[str, Any] = {}
    base = "figure"
    context: dict[str, Any] = {"graph": graph, "analysis": analysis, "base": base}
    save_results(out, case, result, context)  # honest partial before any substantial work
    script_dir = Path(__file__).resolve().parent
    try:
        try:
            config = json.loads((script_dir / "domain.json").read_text(encoding="utf-8"))
            if not isinstance(config, dict) or not isinstance(config.get("domain"), str):
                raise CaseFailure("scripts/domain.json is missing a domain")
        except Exception as exc:
            raise CaseFailure(f"domain configuration cannot be loaded: {exc}") from exc
        base = str(config.get("artifact_base", "figure"))
        context["base"] = base
        if case_id in (None, ""):
            raise CaseFailure("case_id is missing")
        task_path = Path(args.task).resolve() if args.task else case_path.parent / "task.md"
        if not task_path.is_file():
            raise CaseFailure("task.md is missing; task-specific requirements cannot be verified")
        task = task_path.read_text(encoding="utf-8-sig")
        if not task.strip():
            raise CaseFailure("task.md is empty")
        if not args.spec:
            raise CaseFailure("--spec is required: the case Agent must write a source-constrained graph spec in /app/work; no graph was inferred")
        spec_path = Path(args.spec).resolve()
        if not spec_path.is_file():
            raise CaseFailure(f"graph spec does not exist: {args.spec}")
        graph = json.loads(spec_path.read_text(encoding="utf-8-sig"))
        if not isinstance(graph, dict):
            raise CaseFailure("graph spec root must be a JSON object")
        context["graph"] = graph
        write_json(out / "graph.json", graph)
        if not graph.get("sources"):
            result["missing_information"].append({"field": "graph.sources", "reason": "source registry with paths and SHA-256 hashes is required"})
        result["parse"] = {"status": "ok", "notes": [f"loaded case.json, task.md and Agent-authored graph spec {spec_path.name}"]}
        result["change_log"] = [{"file": "graph.json", "change": "copied canonical Agent-authored source-bound graph without semantic inference",
                                  "reason": f"schema={graph.get('schema_version')}; domain={graph.get('domain')}"}]
        save_results(out, case, result, context)
        if graph.get("mode") == "source_preserving_svg_edit":
            return run_edit_workflow(args, case, result, context, graph, case_path, spec_path, task, out, base, config)
        requested_font = args.font if args.font is not None else graph.get("font_family")
        font = discover_font(requested_font)
        all_spec_text = json.dumps(graph, ensure_ascii=False)
        if re.search(r"[\u3400-\u9fff]", all_spec_text) and not font.get("cjk_font_detected"):
            font["result"] = "needs_review"
            font["detail"] += "; CJK labels are present but no CJK font was detected"
        analysis = analyze_spec(graph, config, case_path.parent, spec_path, font)
        context["analysis"] = analysis
        dpi, dpi_issues = parse_dpi(task, graph, config, args.dpi)
        analysis["issues"].extend(dpi_issues)
        if font.get("result") == "needs_review":
            analysis["issues"].append(make_issue("font_review", font.get("detail", "font needs review"), "font", "needs_review"))
        write_json(out / "layout_check.json", analysis)
        write_domain_intermediates(out, str(config["domain"]), graph, analysis)
        result["sources"] = analysis.get("sources", [])
        result["evidence"] = analysis.get("evidence", [])
        result["verification"] = [font, *verification_for_analysis(analysis)]
        result["issues"] = copy.deepcopy(analysis.get("issues", []))
        result["uncertainty"] = [{"issue": "Scientific correctness is not certified by literal quote matching or geometry alone.",
                                  "action": "The case Agent must verify original paper/materials/figures and preserve unresolved scientific ambiguity here or in element evidence."}]
        if font.get("substitution"):
            result["change_log"].append({"file": f"{base}.svg", "change": f"font substituted from {requested_font!r} to {font.get('selected')!r}",
                                         "reason": "requested font was not found by fc-list; review remains blocking"})
        save_results(out, case, result, context)
        svg_path = out / f"{base}.svg"
        svg = render_svg(graph, analysis, str(font.get("selected", "DejaVu Sans")))
        svg_path.write_text(svg, encoding="utf-8", newline="\n")
        svg_checks = inspect_svg(svg_path, graph, analysis)
        result["verification"].extend(svg_checks)
        for check in svg_checks:
            if check["result"] == "fail":
                result["issues"].append(make_issue("svg_editability", check["check"], base + ".svg", detail=check))
        result["artifact"]["editable_source"] = svg_path.name
        result["change_log"].append({"file": svg_path.name, "change": "rendered deterministic layered SVG with source IDs and editable text/tspans",
                                      "reason": f"{analysis.get('node_count', 0)} nodes and {analysis.get('edge_count', 0)} supplied edges; no labels segmented into words"})
        save_results(out, case, result, context)
        hard_failures = [item for item in result["issues"] if item.get("severity") == "fail"]
        if hard_failures:
            result["verification"].append({"check": "PDF/PNG exports deferred until graph validation passes", "result": "needs_review",
                                           "blocking_issue_count": len(hard_failures),
                                           "detail": "A real but incomplete SVG is retained; exports were not represented as successful."})
            result["issues"].append(make_issue("export_deferred", "real exports deferred because source/geometry/domain checks failed", base, "needs_review",
                                                blocking_issue_count=len(hard_failures)))
        else:
            canvas = graph.get("canvas", {})
            exports, export_checks, gray = export_artifacts(svg_path, out, base, (float(canvas.get("width")), float(canvas.get("height"))), dpi)
            result["artifact"]["exports"] = exports
            result["artifact"]["preview"] = f"{base}.png" if f"{base}.png" in exports else f"{base}.pdf" if f"{base}.pdf" in exports else None
            if gray:
                result["artifact"].update(gray)
            result["verification"].extend(export_checks)
            for check in export_checks:
                if check["result"] in ("fail", "needs_review"):
                    result["issues"].append(make_issue("export_review", check["check"], check.get("file"), check["result"],
                                                        detail={key: value for key, value in check.items() if key not in ("check", "result")}))
            result["change_log"].append({"file": f"{base}.pdf/{base}.png", "change": "attempted real SVG->PDF->PNG export and signature/font/pixel inspection",
                                         "reason": f"raster DPI={dpi}; verified exports={exports}"})
        provisional, missing = save_results(out, case, result, context)
        blocking = [item for item in result["issues"] if item.get("severity") in ("fail", "needs_review")]
        blocking_checks = [item for item in result["verification"] if item.get("result") in ("fail", "needs_review")]
        preview_name = str(result["artifact"].get("preview") or "")
        has_real_preview = bool(preview_name.endswith(".png") and (out / preview_name).is_file())
        complete = not missing and not blocking and not blocking_checks and has_real_preview and result["parse"]["status"] == "ok"
        # A usable partial diagram with renderer/font/source review is incomplete;
        # an otherwise rendered answer that cannot satisfy declared contract keys
        # is blocked, rather than masquerading as a merely smaller complete result.
        result["case_status"] = "complete" if complete else "blocked" if missing and has_real_preview else "incomplete"
        result["parse"]["notes"].append(f"case_status={result['case_status']}; blocking_issues={len(blocking)}; blocking_checks={len(blocking_checks)}; unresolved_contract_fields={len(missing)}")
        save_results(out, case, result, context)
        print(json.dumps({"status": result["case_status"], "case_id": case_id, "nodes": analysis.get("node_count", 0),
                          "edges": analysis.get("edge_count", 0), "exports": result["artifact"]["exports"],
                          "issues": len(blocking), "missing_contract_fields": len(missing),
                          "result": str(out / "result.json")}, ensure_ascii=False))
        return 0 if complete else 2 if result["case_status"] == "blocked" else 3
    except Exception as exc:
        result["parse"] = dict(result.get("parse", {"status": "partial", "notes": []}))
        result["parse"]["status"] = "partial" if graph else "failed"
        result["parse"].setdefault("notes", []).append(f"{type(exc).__name__}: {exc}")
        svg_exists = (out / f"{base}.svg").is_file()
        has_partial = bool(svg_exists or result.get("evidence") or result.get("artifact", {}).get("exports"))
        if svg_exists:
            exports = [name for name in (f"{base}.pdf", f"{base}.png") if (out / name).is_file()]
            result["artifact"] = {"editable_source": f"{base}.svg", "exports": exports,
                                  "preview": f"{base}.png" if f"{base}.png" in exports else f"{base}.pdf" if f"{base}.pdf" in exports else None}
        result["case_status"] = "incomplete" if has_partial else "blocked"
        reason = str(exc)
        result["missing_information"] = (result.get("missing_information", []) if isinstance(result.get("missing_information"), list) else []) + [{"field": "diagram_workflow", "reason": reason}]
        result["issues"] = (result.get("issues", []) if isinstance(result.get("issues"), list) else []) + [make_issue("workflow_exception", reason)]
        save_results(out, case, result, context)
        print(json.dumps({"status": result["case_status"], "case_id": case_id, "reason": reason,
                          "result": str(out / "result.json")}, ensure_ascii=False))
        return 3 if has_partial else 2


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser(description=__doc__)
    command.add_argument("--case", required=True, help="case.json for exactly one case")
    command.add_argument("--task", help="task.md; defaults to case.json sibling")
    command.add_argument("--out", required=True, help="output directory for this one case")
    command.add_argument("--spec", help="required Agent-authored source-constrained graph JSON in /app/work")
    command.add_argument("--font", help="requested installed font family; substitution is reported and needs review")
    command.add_argument("--dpi", type=int, help="raster DPI, 50-1200; task conflict is an error")
    return command


if __name__ == "__main__":
    arguments = parser().parse_args()
    sys.exit(run(arguments))
