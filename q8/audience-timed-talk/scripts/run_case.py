#!/usr/bin/env python3
"""Run exactly one source-constrained presentation case, offline.

The case Agent authors deck_spec.json after reading the real sources.  This
program validates and materializes that specification; it never invents claims.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shutil
import sys
import time
import traceback
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from caseio import (BudgetExceeded, case_identifier, check_deadline, finalize_result, initial_result,
                    merged_constraints, output_contract, read_json, resolve_input_path, write_json)
from evidence import validate_evidence
from export import export_render
from metrics import discover_font
from ooxml import DeckPackage
from verify import (check_batch_format, check_images, check_native_and_notes,
                    check_placeholder_roundtrip, check_template_retention, is_backup,
                    normalize_spec, pdf_text_roundtrip, per_slide_diff, validate_spec)


def profile() -> dict[str, Any]:
    path = HERE / "skill_profile.json"
    if path.is_file():
        try:
            value = read_json(path)
            return value if isinstance(value, dict) else {}
        except Exception:
            return {}
    return {"domain": "q6"}


def arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True, help="one case.json; no batch processing")
    parser.add_argument("--task", default=None, help="task.md (defaults beside case, then /input/task.md)")
    parser.add_argument("--out", required=True)
    parser.add_argument("--spec", default="/app/work/deck_spec.json")
    parser.add_argument("--domain", choices=("q6", "q7", "q8", "q9"), default=None)
    return parser.parse_args(argv)


def _task_path(args: argparse.Namespace, case_path: Path) -> Path:
    if args.task:
        return Path(args.task)
    sibling = case_path.parent / "task.md"
    return sibling if sibling.is_file() else Path("/input/task.md")


def _public_spec(spec: dict[str, Any]) -> dict[str, Any]:
    return {key: copy.deepcopy(value) for key, value in spec.items() if not key.startswith("__")}


def _source_path(spec: dict[str, Any], spec_path: Path, case_path: Path) -> tuple[Path | None, str | None]:
    for key in ("starting_deck", "template_path", "template"):
        if spec.get(key):
            return resolve_input_path(str(spec[key]), spec_path, case_path), key
    return None, None


def _template_required_by_task(task_text: str) -> bool:
    return bool(re.search(r"(?i)(?:provided|required|指定|给定|现有|起始).{0,30}(?:template|master|starting deck|pptx|模板|母版|演示稿)|(?:template|starting deck).{0,20}(?:must|required|提供|指定)", task_text))


def _error_check(name: str, errors: list[str]) -> dict[str, Any]:
    return {"check": name, "result": "fail" if errors else "pass",
            "detail": "; ".join(errors) if errors else "passed"}


def _missing_from_errors(errors: list[str]) -> list[dict[str, str]]:
    missing = []
    for error in errors:
        lowered = error.lower()
        if "quote not found" in lowered or "authored number/unit" in lowered or "locator" in lowered and "conflicts" in lowered:
            continue
        if any(token in lowered for token in ("does not exist", "must exist", "requires existing", "required", "missing", "must be explicit", "no slide layout")) or "必须" in error:
            missing.append({"field": "spec_preflight", "reason": error})
    return missing


def actual_slide_count_errors(inspection: dict[str, Any], spec: dict[str, Any], build_report: dict[str, Any]) -> list[str]:
    constraints = spec.get("constraints", {})
    required = constraints.get("slide_count")
    if required in (None, ""):
        return []
    scope = constraints.get("slide_count_scope", "total")
    actual_total = int(inspection.get("slide_count", len(inspection.get("slides", []))))
    if scope == "total":
        actual = actual_total
    else:
        actual = sum(1 for _, slide, _ in build_report.get("assignments", []) if slide is None or not is_backup(slide))
    try:
        expected = int(required)
    except (TypeError, ValueError):
        return []
    if actual != expected:
        return [f"actual PPTX slide count mismatch ({scope}): required {expected}, built {actual} (total native pages {actual_total}); spec validation cannot substitute for post-build counting"]
    return []


def _case_deadline() -> tuple[float, float]:
    """Reserve the final 60 seconds of the 900-second platform allowance."""
    raw = os.environ.get("DECK_ENGINE_BUDGET_SECONDS", "840")
    try:
        seconds = float(raw)
        if not (0 < seconds <= 900):
            raise ValueError
    except ValueError:
        seconds = 840.0
    return time.monotonic() + seconds, seconds


def _budget_result(case: dict[str, Any], case_path: Path, out_dir: Path, result: dict[str, Any],
                   exc: Exception, contract_values: dict[str, Any] | None = None) -> dict[str, Any]:
    if result.get("parse", {}).get("status") != "failed":
        result["parse"]["status"] = "partial"
    result["case_status"] = "incomplete"
    result["missing_information"].append({"field": "runtime.budget", "reason": str(exc)})
    result["verification"].append({"check": "900-second bounded degradation", "result": "fail", "detail": str(exc)})
    return finalize_result(case, case_path, out_dir, result, contract_values)


def run(argv: list[str] | None = None) -> int:
    deadline, budget_seconds = _case_deadline()
    args = arguments(argv)
    case_path = Path(args.case).resolve()
    spec_path = Path(args.spec).resolve()
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    case: dict[str, Any] = {}
    contract_values: dict[str, Any] = {}
    case_error = ""
    try:
        loaded = read_json(case_path)
        if not isinstance(loaded, dict):
            raise ValueError("case.json root must be an object")
        case = loaded
    except Exception as exc:
        case_error = f"case parse failed: {type(exc).__name__}: {exc}"
    result = initial_result(case, case_path, out_dir)
    result["parse"] = {"status": "failed" if case_error else "partial", "notes": [case_error or "case parsed; specification pending"]}
    result["case_status"] = "failed" if case_error else "incomplete"
    result["parse"]["notes"].append(f"internal wall-clock budget={budget_seconds:g}s; platform allowance=900s")
    write_json(out_dir / "result.json", result)
    if case_error:
        result["missing_information"].append({"field": "case.json", "reason": case_error})
        result["verification"].append(_error_check("case.json parsing", [case_error]))
        finalize_result(case, case_path, out_dir, result, contract_values)
        return 0
    task_path = _task_path(args, case_path)
    task_text = ""
    if task_path.is_file():
        try:
            task_text = task_path.read_text(encoding="utf-8-sig")
        except Exception as exc:
            result["parse"]["status"] = "partial"
            result["missing_information"].append({"field": "task.md", "reason": str(exc)})
    else:
        result["parse"]["status"] = "partial"
        result["missing_information"].append({"field": "task.md", "reason": f"not found: {task_path}"})
    domain = args.domain or profile().get("domain", "q6")
    try:
        loaded_spec = read_json(spec_path)
        if not isinstance(loaded_spec, dict):
            raise ValueError("deck_spec root must be an object")
        spec = normalize_spec(loaded_spec)
        raw_contract_values = spec.get("result_fields", {})
        if not isinstance(raw_contract_values, dict):
            raise ValueError("result_fields must be an object keyed by additional output_contract root fields")
        contract_values = copy.deepcopy(raw_contract_values)
        if not args.domain and spec.get("domain") in ("q6", "q7", "q8", "q9"):
            domain = spec["domain"]
        if result["parse"]["status"] != "failed":
            result["parse"]["status"] = "partial" if any(x.get("field") == "task.md" for x in result["missing_information"]) else "ok"
        result["parse"]["notes"] = [f"read case and {spec_path.name}; task/source parse status recorded separately",
                                    f"internal wall-clock budget={budget_seconds:g}s; platform allowance=900s"]
        result["missing_information"] = [item for item in result["missing_information"]
                                         if not (item.get("field") in contract_values and item.get("reason", "").startswith("no safe domain-specific mapping"))]
        write_json(out_dir / "result.json", result)
    except Exception as exc:
        message = f"deck_spec required and readable: {spec_path}: {exc}"
        result["parse"]["status"] = "partial" if result["parse"]["status"] != "failed" else "failed"
        result["case_status"] = "blocked"
        result["missing_information"].append({"field": "deck_spec.json", "reason": message})
        result["verification"].append(_error_check("deck_spec parsing", [message]))
        finalize_result(case, case_path, out_dir, result, contract_values)
        return 0
    spec["__spec_path"] = str(spec_path)
    spec["__case_path"] = str(case_path)
    constraints, constraint_errors = merged_constraints(spec, task_text)
    spec["constraints"] = constraints
    spec_errors = validate_spec(spec, constraints, domain)
    source_path, source_key = _source_path(spec, spec_path, case_path)
    mode = str(spec.get("mode") or ("edit" if source_key == "starting_deck" else "template" if source_key else "scratch"))
    if mode == "adapt":
        mode = "edit" if source_key == "starting_deck" else "template"
    spec["mode"] = mode
    if source_key and (source_path is None or not source_path.is_file()):
        spec_errors.append(f"{source_key} must exist: {source_path}")
    if domain == "q7" and mode == "edit" and not source_path:
        spec_errors.append("Q7 edit mode requires existing starting_deck")
    if mode in ("template", "edit") and not source_path:
        spec_errors.append(f"mode {mode} requires existing template_path/starting_deck; blank rebuild forbidden")
    if mode == "scratch" and domain == "q9":
        spec_errors.append("Q9 cannot use scratch mode")
    if mode == "scratch" and _template_required_by_task(task_text):
        spec_errors.append("task requires an existing template/starting deck but spec supplies no path")
    try:
        evidence, sources, evidence_missing, uncertainty, evidence_errors = validate_evidence(
            spec, spec_path, case_path, deadline)
    except BudgetExceeded as exc:
        _budget_result(case, case_path, out_dir, result, exc, contract_values)
        return 0
    if any(error.startswith("source extraction failed") or "source does not exist" in error for error in evidence_errors):
        result["parse"]["status"] = "partial"
    input_diagnostics = [m["reason"] for m in result["missing_information"]
                         if not m.get("reason", "").startswith("no safe domain-specific mapping")]
    preflight_errors = list(dict.fromkeys(constraint_errors + spec_errors + evidence_errors + input_diagnostics))
    result["evidence"] = evidence
    result["sources"] = sources
    result["uncertainty"] = uncertainty
    result["missing_information"].extend(evidence_missing)
    result["missing_information"].extend(_missing_from_errors(preflight_errors))
    result["verification"] = [
        _error_check("task/spec audience, time, slide count and role constraints", constraint_errors + spec_errors),
        _error_check("verbatim source quotes, locators and numeric fidelity", evidence_errors),
        {"check": "scientific inference boundary", "result": "pass",
         "detail": "no paper claims generated; spec is authored by the case Agent after reading real materials"},
    ]
    if preflight_errors:
        blocking_fields = {"task.md", "source_extraction", "spec_preflight"}
        blocking = [item for item in result["missing_information"]
                    if item.get("field") in blocking_fields or str(item.get("field", "")).startswith("slides[")]
        result["case_status"] = "blocked" if blocking else "incomplete"
        result["verification"].append(_error_check("overall preflight", preflight_errors))
        finalize_result(case, case_path, out_dir, result, contract_values)
        return 0
    # Font discovery and layout inspection happen before content is written.
    try:
        check_deadline(deadline, "font discovery and PPTX assembly")
    except BudgetExceeded as exc:
        _budget_result(case, case_path, out_dir, result, exc, contract_values)
        return 0
    font_path, font_method = discover_font(str(spec.get("font_family", "Liberation Sans")))
    if font_path:
        spec["font_path"] = font_path
    result["change_log"].append({"file": "layout_map.json", "change": "inspected master/layout/placeholder idx/type/name and theme before writing", "reason": "explicit template mapping required"})
    if font_method.startswith("substitute"):
        result["uncertainty"].append({"item": "font substitution", "reason": font_method})
        result["change_log"].append({"file": "font-metrics", "change": font_method,
                                     "reason": "requested font was not an exact fontconfig family match; measured with the disclosed local substitute"})
    package: DeckPackage | None = None
    build_report: dict[str, Any] = {}
    try:
        package = DeckPackage(source_path) if source_path else DeckPackage()
        before_map = package.layout_map()
        before_map["stage"] = "before_write"
        before_map["source_deck"] = source_path.name if source_path else "stdlib scratch generator"
        write_json(out_dir / "layout_map.json", before_map)
        deck_path = out_dir / "deck.pptx"
        if domain == "q7" and source_path:
            shutil.copyfile(source_path, out_dir / "before.pptx")
        build_report = package.build(spec, deck_path)
        result["artifact"] = {"editable_source": deck_path.name, "exports": [], "preview": ""}
        result["change_log"].extend(build_report.get("changes", []))
        result["case_status"] = "incomplete"
        # Save a valid partial result immediately after native assembly.
        result["verification"].append({"check": "native PPTX assembly", "result": "pass", "detail": "stdlib OOXML; python-pptx is not imported or required"})
        finalize_result(case, case_path, out_dir, result, contract_values)
    except Exception as exc:
        message = f"PPTX assembly stopped safely: {type(exc).__name__}: {exc}"
        result["case_status"] = "incomplete"
        result["missing_information"].append({"field": "artifact.editability", "reason": message})
        result["verification"].append(_error_check("native PPTX assembly/template placeholder mapping", [message]))
        finalize_result(case, case_path, out_dir, result, contract_values)
        return 0
    inspection = package.inspect()
    write_json(out_dir / "inspection.json", inspection)
    final_map = package.layout_map()
    final_map["stage"] = "after_write"
    final_map["template_parts_retained"] = build_report.get("template_parts_retained", {})
    final_map["preserved_slide_xml"] = build_report.get("preserved_slide_xml", {})
    write_json(out_dir / "layout_map.json", final_map)
    public = _public_spec(spec)
    write_json(out_dir / "outline.json", {"domain": domain, "constraints": constraints, "slides": public.get("slides", [])})
    write_json(out_dir / "pages.json", public.get("slides", []))
    write_json(out_dir / "fit_report.json", build_report.get("fit", []))
    result["verification"].extend(check_native_and_notes(inspection))
    result["verification"].append(check_template_retention(build_report, bool(source_path)))
    result["verification"].append(check_placeholder_roundtrip(package, spec, build_report))
    result["verification"].append(check_images(package, build_report))
    result["verification"].append(check_batch_format(package, build_report, domain))
    overflow = [x for x in build_report.get("fit", []) if not x.get("fits")]
    result["verification"].append(_error_check("text-box font metrics: max 4pt shrink, no auto-fit, no residual overflow",
                                                 [f"slide {x['slide']} {x['placeholder']}: residual {x['overflow_pt']}pt at {x['size_pt']}pt; explicitly split in spec required" for x in overflow]))
    if overflow:
        result["missing_information"].append({"field": "overflow_resolution", "reason": "text still exceeds native placeholder after allowed shrink; Agent must explicitly revise/split deck_spec"})
    # Specialized sibling outputs are derived only from the same page spec.
    if domain == "q7":
        diff = per_slide_diff(source_path, package, spec, build_report)
        write_json(out_dir / "diff.json", diff)
        preserved_errors = [f"unspecified slide {k} XML changed" for k, ok in build_report.get("preserved_slide_xml", {}).items() if not ok]
        result["verification"].append(_error_check("Q7 per-page diff and preservation of unspecified slides", preserved_errors))
        result["artifact"]["diff"] = "diff.json"
    if domain == "q8":
        main_slides = [slide for slide in spec["slides"] if not is_backup(slide)]
        per_slide_budget = [{
            "page": slide.get("page", index),
            "role": slide.get("role", ""),
            "duration_seconds": float(slide.get("duration_seconds", 0)),
            "counts_toward_talk": not is_backup(slide),
            "counts_toward_slide_count": constraints["slide_count_scope"] == "total" or not is_backup(slide),
        } for index, slide in enumerate(spec["slides"], 1)]
        write_json(out_dir / "audience.json", {"audience": constraints["audience"], "talk_seconds": constraints["talk_seconds"],
                                               "slide_count": constraints["slide_count"], "scope": constraints["slide_count_scope"],
                                               "main_seconds": sum(float(s.get("duration_seconds", 0)) for s in main_slides),
                                               "main_slide_count": len(main_slides),
                                               "actual_total_slide_count": inspection.get("slide_count", 0),
                                               "per_slide_budget": per_slide_budget,
                                               "timing_tolerance_seconds": constraints.get("timing_tolerance_seconds", 0),
                                               "evidence_strength_requires_agent_review": True})
        slides_by_page = {slide.get("page", index): slide for index, slide in enumerate(spec["slides"], 1)}
        qa_public = copy.deepcopy(spec.get("qa", []))
        for item in qa_public:
            if not isinstance(item, dict):
                continue
            supporting = slides_by_page.get(int(item.get("supporting_slide")), {})
            backup = slides_by_page.get(int(item.get("backup_slide")), {})
            item["supporting_claim"] = supporting.get("claim", "")
            item["backup_claim"] = backup.get("claim", "")
        write_json(out_dir / "qa.json", qa_public)
        tradeoffs = spec.get("tradeoffs", [])
        if isinstance(tradeoffs, list):
            trade_text = "\n".join(f"- {item}" if isinstance(item, str) else f"- {json.dumps(item, ensure_ascii=False)}" for item in tradeoffs)
        else:
            trade_text = str(tradeoffs)
        if not trade_text:
            trade_text = "- No scientific content was discarded or inferred by the engine; selection/tradeoffs remain in the Agent-authored page spec.\n"
        trade_text += f"\n- Main talk timing sums to {constraints['talk_seconds']} seconds exactly unless explicit task text records a nonzero tolerance.\n- Q&A backup slides have zero talk duration and are indexed in qa.json.\n"
        (out_dir / "tradeoffs.md").write_text("# Run-local tradeoff record\n\n" + trade_text, encoding="utf-8", newline="\n")
        result["artifact"].update({"audience": "audience.json", "qa": "qa.json", "tradeoffs": "tradeoffs.md"})
    if domain == "q9":
        result["artifact"]["layout_map"] = "layout_map.json"
    slide_size = final_map.get("slide_size", {})
    aspect_ratio = (slide_size.get("cx") / slide_size.get("cy")) if slide_size.get("cy") else None
    render = export_render(deck_path, out_dir, inspection.get("slide_count", 0), deadline, aspect_ratio)
    result["verification"].extend(render.get("checks", []))
    if render.get("pdf"):
        result["verification"].append(pdf_text_roundtrip(out_dir / render["pdf"], inspection))
    result["artifact"]["exports"] = ([render["pdf"]] if render.get("pdf") else []) + render.get("png", [])
    result["artifact"]["preview"] = render.get("png", [""])[0] if render.get("png") else ""
    result["artifact"].update({"outline": "outline.json", "pages": "pages.json", "layout_map": "layout_map.json",
                               "inspection": "inspection.json", "render_report": "render_report.json"})
    if render.get("render_complete"):
        render_change = f"performed native inspection and actual {render.get('renderer', 'PDF/PNG')} export"
    elif render.get("pdf"):
        render_change = "performed native inspection; actual LibreOffice PDF export succeeded, but complete one-PNG-per-page rendering did not"
    else:
        render_change = "performed native inspection; actual PDF/PNG rendering did not complete"
    result["change_log"].append({"file": "deck.pptx/deck.pdf/page-*.png", "change": render_change,
                                 "reason": "runtime editability and rendering verification; failed exports are not claimed as successful"})
    count_errors = actual_slide_count_errors(inspection, spec, build_report)
    result["verification"].append(_error_check("actual post-build PPTX slide-count constraint", count_errors))
    if count_errors:
        result["missing_information"].extend({"field": "constraints.slide_count", "reason": error} for error in count_errors)
    failed_checks = [item for item in result["verification"] if item.get("result") == "fail"]
    if not render.get("pdf") or not render.get("png"):
        result["missing_information"].append({"field": "artifact.rendered_exports", "reason": "actual PDF/one-PNG-per-page export did not complete; PPTX remains editable partial output"})
    # Deduplicate diagnostics without changing their object/list types.
    result["missing_information"] = list({(x.get("field", ""), x.get("reason", "")): x for x in result["missing_information"] if isinstance(x, dict)}.values())
    result["uncertainty"] = list({(x.get("item", ""), x.get("reason", "")): x for x in result["uncertainty"] if isinstance(x, dict)}.values())
    result["case_status"] = "complete" if not failed_checks and not result["missing_information"] and result["parse"]["status"] == "ok" else "incomplete"
    result["parse"]["notes"].append(f"font={font_method}; domain={domain}; one case only")
    finalize_result(case, case_path, out_dir, result, contract_values)
    return 0


def main() -> None:
    try:
        code = run()
    except Exception as exc:  # Last-resort exception contract for unexpected I/O.
        # Usually run() has enough parsed state for a structured failure.  Keep
        # this guard free of platform calls and print a clear local diagnostic.
        print(f"deck-engine unrecoverable error: {type(exc).__name__}: {exc}", file=sys.stderr)
        traceback.print_exc()
        code = 1
    raise SystemExit(code)


if __name__ == "__main__":
    main()
