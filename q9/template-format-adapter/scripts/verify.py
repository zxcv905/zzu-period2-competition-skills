#!/usr/bin/env python3
"""Specification, timing, native OOXML, template and per-page diff checks."""
from __future__ import annotations

import copy
import difflib
import hashlib
import json
import math
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from evidence import evidence_coverage_by_role, evidence_for_slide, normalize_text
from ooxml import (A, NS, P, R, DeckPackage, all_shapes, direct_geometry, rels_part,
                   resolve_target, shape_placeholder, shape_text)

BACKUP_ROLES = {"backup", "qa_backup", "appendix", "问答", "备用"}
ALLOWED_STRENGTH = {"strong", "moderate", "weak", "speculative", "强", "中", "弱", "推测"}


def normalize_spec(spec: dict[str, Any]) -> dict[str, Any]:
    spec = copy.deepcopy(spec)
    if "slides" not in spec and isinstance(spec.get("outline"), list):
        pages = spec.get("pages", spec.get("slots", []))
        by_page = {item.get("page"): item for item in pages if isinstance(item, dict)} if isinstance(pages, list) else {}
        slides = []
        for index, outline in enumerate(spec["outline"], 1):
            merged = dict(outline)
            page_data = by_page.get(outline.get("page", index), {})
            merged["slots"] = dict(page_data.get("slots", page_data)) if isinstance(page_data, dict) else {}
            merged.setdefault("page", outline.get("page", index))
            slides.append(merged)
        spec["slides"] = slides
    return spec


def is_backup(slide: dict[str, Any]) -> bool:
    return str(slide.get("role", "")).strip().casefold() in BACKUP_ROLES or bool(slide.get("backup"))


def notes_duplicate(slide: dict[str, Any]) -> tuple[bool, float]:
    notes = normalize_text(slide.get("notes"))
    if not notes:
        return True, 1.0
    slots = slide.get("slots", {}) if isinstance(slide.get("slots"), dict) else {}
    body = slots.get("body", [])
    visible_parts = [slide.get("claim", ""), slots.get("title", "")]
    visible_parts.extend(body if isinstance(body, list) else [body])
    visible = normalize_text(" ".join(str(x) for x in visible_parts))
    if not visible:
        return False, 0.0
    ratio = difflib.SequenceMatcher(None, notes.casefold(), visible.casefold()).ratio()
    duplicate = notes.casefold() == visible.casefold()
    if len(notes) > 20 and notes.casefold() in visible.casefold():
        duplicate = True
    # Repetition of every substantive sentence is duplication even if headings
    # differ.  Transition language is checked separately and is not a loophole.
    sentences = [normalize_text(x) for x in re.split(r"[.!?。！？]", notes) if len(normalize_text(x)) > 12]
    if sentences and all(sentence.casefold() in visible.casefold() for sentence in sentences):
        duplicate = True
    return duplicate or ratio >= 0.88, ratio


def validate_spec(spec: dict[str, Any], constraints: dict[str, Any], domain: str) -> list[str]:
    errors = []
    slides = spec.get("slides", [])
    if not isinstance(slides, list) or not slides:
        return ["deck_spec must contain a non-empty slides (or outline + pages) list"]
    claims: dict[str, int] = {}
    page_identities: dict[int, int] = {}
    for index, slide in enumerate(slides, 1):
        if not isinstance(slide, dict):
            errors.append(f"slide {index}: expected object")
            continue
        if slide.get("action") == "preserve" and not slide.get("claim"):
            continue
        raw_page = slide.get("page", index)
        if not isinstance(raw_page, int) or isinstance(raw_page, bool) or raw_page < 1:
            errors.append(f"slide {index}: page must be a positive integer for evidence mapping")
        else:
            if raw_page in page_identities:
                errors.append(f"slide {index}: page identity duplicates slide {page_identities[raw_page]}")
            page_identities[raw_page] = index
            if domain in ("q6", "q9") and str(spec.get("mode", "scratch")) not in ("edit",) and raw_page != index:
                errors.append(f"slide {index}: {domain.upper()} page identity must match authored output order ({index}), got {raw_page}")
        for field in ("role", "claim", "notes", "transition"): 
            if not normalize_text(slide.get(field)):
                errors.append(f"slide {index}: {field} is required")
        claim_key = normalize_text(slide.get("claim")).casefold()
        if claim_key in claims:
            errors.append(f"slide {index}: claim duplicates slide {claims[claim_key]}")
        elif claim_key:
            claims[claim_key] = index
        duplicate, ratio = notes_duplicate(slide)
        if duplicate:
            errors.append(f"slide {index}: speaker notes duplicate page claim/title/body (similarity={ratio:.2f})")
        slots = slide.get("slots", {})
        if not slide.get("preserve_content"):
            if not isinstance(slots, dict) or not normalize_text(slots.get("title")) or "body" not in slots:
                errors.append(f"slide {index}: slots.title and slots.body are required for authored content")
        images = slots.get("images", []) if isinstance(slots, dict) else []
        if images and not isinstance(images, list):
            errors.append(f"slide {index}: slots.images must be a list")
        elif isinstance(images, list) and any(not isinstance(image, dict) for image in images):
            errors.append(f"slide {index}: every slots.images item must be an object")
    errors.extend(evidence_coverage_by_role(slides, domain))
    scope = constraints.get("slide_count_scope", "total")
    counted = [s for s in slides if scope == "total" or not is_backup(s)] if isinstance(slides, list) else []
    required_count = constraints.get("slide_count")
    if required_count not in (None, ""):
        try:
            required_count_int = int(required_count)
            if len(counted) != required_count_int:
                errors.append(f"slide_count mismatch ({scope}): required {required_count_int}, spec has {len(counted)}")
        except (TypeError, ValueError):
            errors.append("constraints.slide_count must be an integer")
    talk_seconds = constraints.get("talk_seconds")
    if talk_seconds not in (None, ""):
        try:
            target = float(talk_seconds)
            if not math.isfinite(target) or target <= 0:
                errors.append("talk_seconds must be finite and positive")
            durations = []
            for index, slide in enumerate(slides, 1):
                raw_duration = slide.get("duration_seconds", 0 if is_backup(slide) else None)
                if is_backup(slide):
                    duration = float(raw_duration)
                    if not math.isfinite(duration) or duration != 0:
                        errors.append(f"slide {index}: backup duration must be finite 0 and excluded from talk")
                elif raw_duration in (None, ""):
                    errors.append(f"slide {index}: duration_seconds is required when talk time is constrained")
                else:
                    duration = float(raw_duration)
                    if not math.isfinite(duration) or duration <= 0:
                        errors.append(f"slide {index}: main-slide duration_seconds must be finite and positive")
                    else:
                        durations.append(duration)
            total = sum(durations)
            tolerance = 0.0
            if "timing_tolerance_seconds" in constraints and str(constraints["timing_tolerance_seconds"]) != "":
                tolerance = float(constraints["timing_tolerance_seconds"])
            if not math.isfinite(tolerance) or tolerance < 0:
                errors.append("timing tolerance must be finite and nonnegative")
            if math.isfinite(total) and math.isfinite(target) and math.isfinite(tolerance) and abs(total - target) > tolerance + 1e-6:
                errors.append(f"main-slide durations total {total:g}s, talk target {target:g}s, explicit tolerance {tolerance:g}s")
        except (TypeError, ValueError):
            errors.append("talk_seconds and duration_seconds must be numeric")
    if domain == "q6":
        required = ["question", "method", "results", "limitations"]
        # Detailed role aliases and locators are checked by evidence.py.
        if not any(str(s.get("role", "")).casefold() in ("conclusion", "conclusions", "结论", "limitations", "limitation") for s in slides):
            errors.append("Q6 requires a conclusion/limitations endpoint, not results-only slides")
    if domain == "q8":
        if not normalize_text(constraints.get("audience")):
            errors.append("Q8 audience must be explicit in task/spec")
        if talk_seconds in (None, ""):
            errors.append("Q8 talk_seconds must be explicit in task/spec")
        if required_count in (None, ""):
            errors.append("Q8 slide_count must be explicit in task/spec")
        if not any(is_backup(s) for s in slides):
            errors.append("Q8 requires at least one appendix/Q&A backup slide")
        strengths = {str(s.get("evidence_strength", "")).strip().casefold() for s in slides}
        for index, slide in enumerate(slides, 1):
            if not slide.get("evidence_strength"):
                errors.append(f"Q8 slide {index}: evidence_strength is required")
            elif str(slide["evidence_strength"]).casefold() not in ALLOWED_STRENGTH:
                errors.append(f"Q8 slide {index}: unknown evidence_strength")
            if str(slide.get("evidence_strength", "")).casefold() in ("weak", "speculative", "弱", "推测"):
                visible_slots = slide.get("slots", {}) if isinstance(slide.get("slots", {}), dict) else {}
                body = visible_slots.get("body", [])
                visible_parts = [slide.get("claim", ""), visible_slots.get("title", "")]
                visible_parts.extend(body if isinstance(body, list) else [body])
                visible_claim = " ".join(str(part) for part in visible_parts)
                if re.search(r"(?i)\b(?:proves?|conclusive|definitive|causes?|guarantees?)\b|证明|定论|必然|保证", visible_claim):
                    errors.append(f"Q8 slide {index}: weak/speculative evidence cannot carry causal/definitive wording in metadata or visible title/body")
        qa = spec.get("qa", [])
        if not isinstance(qa, list) or not qa:
            errors.append("Q8 requires non-empty qa list with answer and slide mappings")
        else:
            backup_pages = {int(s.get("page", i)) for i, s in enumerate(slides, 1) if is_backup(s)}
            all_pages = set(range(1, len(slides) + 1))
            for qindex, item in enumerate(qa, 1):
                if not isinstance(item, dict):
                    errors.append(f"qa[{qindex}] must be object")
                    continue
                if not normalize_text(item.get("question")) or not item.get("answer_points"):
                    errors.append(f"qa[{qindex}] needs question and answer_points")
                if not item.get("evidence"):
                    errors.append(f"qa[{qindex}] needs source evidence")
                try:
                    if int(item.get("backup_slide")) not in backup_pages:
                        errors.append(f"qa[{qindex}] backup_slide must refer to a backup page")
                    if int(item.get("supporting_slide")) not in all_pages:
                        errors.append(f"qa[{qindex}] supporting_slide outside deck")
                except (TypeError, ValueError):
                    errors.append(f"qa[{qindex}] supporting_slide and backup_slide must be integers")
            if len(qa) < 8:
                # This is a guide recommendation, not a hidden rejection rule.
                spec.setdefault("qa_advisory", "Fewer than eight anticipated questions; sufficiency requires case-Agent judgment.")
    if domain == "q9":
        if not spec.get("template_path") and not spec.get("starting_deck"):
            errors.append("Q9 requires explicit existing template_path or starting_deck")
        if str(spec.get("mode", "template")) not in ("template", "edit", "adapt"):
            errors.append("Q9 mode must be template/edit/adapt; silent scratch rebuild is forbidden")
    return list(dict.fromkeys(errors))


def check_native_and_notes(inspection: dict[str, Any]) -> list[dict[str, Any]]:
    slides = inspection.get("slides", [])
    no_text = [s["slide"] for s in slides if s.get("native_text_shapes", 0) < 1]
    no_notes = [s["slide"] for s in slides if not normalize_text(s.get("notes"))]
    return [
        {"check": "PPTX zip and XML parse", "result": "pass" if inspection.get("zip_readable") and not inspection.get("xml_errors") else "fail",
         "detail": "; ".join(inspection.get("xml_errors", [])) or f"parsed native OOXML with {len(slides)} slides"},
        {"check": "internal OOXML relationships", "result": "pass" if not inspection.get("relationship_errors") else "fail",
         "detail": "; ".join(inspection.get("relationship_errors", [])[:5]) or "all internal relationship targets exist"},
        {"check": "editable native text on every slide", "result": "pass" if slides and not no_text else "fail",
         "detail": f"slides without native text: {no_text}" if no_text else "a:t text elements present on every page; no page-image substitution"},
        {"check": "speaker notes on every slide", "result": "pass" if slides and not no_notes else "fail",
         "detail": f"slides without notes: {no_notes}" if no_notes else f"read back notes for {len(slides)} pages"},
    ]


def check_template_retention(build_report: dict[str, Any], source_required: bool) -> dict[str, Any]:
    retained = build_report.get("template_parts_retained", {})
    flattened = [ok for group in retained.values() for ok in group.values()]
    if not source_required:
        return {"check": "master/layout/theme inheritance", "result": "pass" if flattened and all(flattened) else "fail",
                "detail": "stdlib scratch package includes native master/layout/theme"}
    ok = bool(flattened) and all(flattened)
    return {"check": "existing master/layout/theme/footer parts preserved", "result": "pass" if ok else "fail",
            "detail": f"byte-identical retained parts: {sum(flattened)}/{len(flattened)}"}


def check_placeholder_roundtrip(package: DeckPackage, spec: dict[str, Any], build_report: dict[str, Any]) -> dict[str, Any]:
    errors = []
    for handle, slide, index in build_report.get("assignments", []):
        if slide is None or slide.get("action") in ("preserve",) or slide.get("preserve_content"):
            continue
        root = package.root(handle.path)
        slots = slide.get("slots", {}) if isinstance(slide.get("slots"), dict) else {}
        ph_map = slide.get("placeholders", {}) if isinstance(slide.get("placeholders"), dict) else {}
        selected: dict[str, ET.Element] = {}
        for semantic, expected_types in (("title", ("title", "ctrTitle")), ("body", ("body", "obj", "subTitle"))):
            raw_idx = ph_map.get(semantic, slots.get(semantic + "_placeholder_idx"))
            candidates = []
            for shape in all_shapes(root):
                if shape.find("p:txBody", NS) is None:
                    continue
                ph = shape_placeholder(shape)
                if ph is None:
                    continue
                if raw_idx not in (None, "") and str(ph["idx"]) != str(raw_idx):
                    continue
                if raw_idx in (None, "") and ph["type"] not in expected_types:
                    continue
                candidates.append(shape)
            if len(candidates) != 1:
                errors.append(f"slide {index}: {semantic} placeholder idx={raw_idx!r} resolved to {len(candidates)} shapes")
                continue
            shape = candidates[0]
            actual_ph = shape_placeholder(shape) or {}
            if actual_ph.get("type") not in expected_types:
                errors.append(f"slide {index}: {semantic} idx={raw_idx!r} resolved to wrong type {actual_ph.get('type')!r}")
            selected[semantic] = shape
        title = normalize_text(slots.get("title", slide.get("claim")))
        if "title" not in selected or normalize_text(title) not in normalize_text(shape_text(selected["title"])):
            errors.append(f"slide {index}: title placeholder roundtrip failed")
        body_value = slots.get("body", [])
        expected_body = list(body_value) if isinstance(body_value, list) else [body_value]
        claim = str(slide.get("claim", ""))
        if claim and claim not in str(title) and not any(claim in str(item) for item in expected_body):
            expected_body.insert(0, claim)
        actual_body = normalize_text(shape_text(selected["body"])) if "body" in selected else ""
        if "body" not in selected or any(normalize_text(item) not in actual_body for item in expected_body if normalize_text(item)):
            errors.append(f"slide {index}: body placeholder roundtrip failed")
        layout = package._layout_for_slide(handle.path)
        if not layout or layout not in package.files:
            errors.append(f"slide {index}: slide-to-layout relationship missing")
        elif build_report.get("source_slide_count") == 0 and slide.get("layout") not in (None, ""):
            try:
                if package._layout_part(slide.get("layout")) != layout:
                    errors.append(f"slide {index}: inherited layout differs from requested {slide.get('layout')!r}")
            except (KeyError, IndexError, ValueError) as exc:
                errors.append(f"slide {index}: requested layout cannot be resolved: {exc}")
        notes = normalize_text(package.notes_text(handle.path))
        if normalize_text(slide.get("notes")) not in notes:
            errors.append(f"slide {index}: notes roundtrip failed")
        if "Transition: " + normalize_text(slide.get("transition")) not in notes:
            errors.append(f"slide {index}: transition roundtrip failed")
        if spec.get("domain") in ("q6", "q9") and "Evidence:" not in notes:
            errors.append(f"slide {index}: source-locator cue missing from speaker notes")
    return {"check": "placeholder idx/type, layout inheritance, notes and evidence readback", "result": "pass" if not errors else "fail",
            "detail": "; ".join(errors) or "title/body idx and type, slide-layout relationship, notes, evidence and transition round-tripped"}


def check_images(package: DeckPackage, build_report: dict[str, Any]) -> dict[str, Any]:
    image_changes = [item for item in build_report.get("changes", []) if "source_ratio" in item]
    errors = []
    inspection = package.inspect()
    by_slide = {record["slide"]: record for record in inspection.get("slides", [])}
    for item in image_changes:
        number = item.get("slide")
        source_ratio = float(item["source_ratio"])
        if source_ratio <= 0 or abs(source_ratio - float(item["placed_ratio"])) / source_ratio > 0.01:
            errors.append(f"slide {number}: image ratio changed")
        media_part = item.get("media_part")
        if media_part not in package.files:
            errors.append(f"slide {number}: embedded media part missing: {media_part}")
        elif item.get("source_sha256") and hashlib.sha256(package.files[media_part]).hexdigest() != item["source_sha256"]:
            errors.append(f"slide {number}: embedded media bytes differ from the supplied source image")
        record = by_slide.get(number, {})
        matches = [image for image in record.get("images", []) if image.get("embed") == item.get("embed")]
        if len(matches) != 1:
            errors.append(f"slide {number}: authored image relationship {item.get('embed')} readback count={len(matches)}")
            continue
        geometry = matches[0].get("geometry") or {}
        for key in ("x", "y", "cx", "cy"):
            if geometry.get(key) != item.get(key):
                errors.append(f"slide {number}: placed image {key} differs from contain report")
        if geometry.get("cx", 0) <= 0 or geometry.get("cy", 0) <= 0 or abs(geometry["cx"] / geometry["cy"] - source_ratio) / source_ratio > 0.01:
            errors.append(f"slide {number}: actual PPTX image geometry is stretched")
        if geometry.get("cx", 0) > item.get("container_cx", 0) or geometry.get("cy", 0) > item.get("container_cy", 0):
            errors.append(f"slide {number}: actual image exceeds its container")
        relname = rels_part(str(item.get("file", "")))
        if relname not in package.files:
            errors.append(f"slide {number}: slide relationship part missing")
        else:
            targets = [resolve_target(str(item.get("file")), rel.get("Target", "")) for rel in package.root(relname)
                       if rel.get("Id") == item.get("embed") and rel.get("Type") == R + "/image"]
            if targets != [media_part]:
                errors.append(f"slide {number}: image relationship does not resolve to authored media")
    if build_report.get("mode") != "edit":
        expected: dict[Any, set[Any]] = {}
        for item in image_changes:
            expected.setdefault(item.get("slide"), set()).add(item.get("embed"))
        for handle, slide, index in build_report.get("assignments", []):
            if slide is None or slide.get("action") == "preserve":
                continue
            actual = {image.get("embed") for image in by_slide.get(index, {}).get("images", []) if image.get("embed")}
            if actual != expected.get(index, set()):
                errors.append(f"slide {index}: template/sample pictures differ from image-specific authored evidence set")
    return {"check": "image source bytes, relationships, actual aspect contain and per-slide provenance", "result": "pass" if not errors else "fail",
            "detail": "; ".join(errors) or f"checked {len(image_changes)} inserted images against native PPTX readback; exact source bytes and no stretching"}


def check_no_autofit_and_font_floor(package: DeckPackage, build_report: dict[str, Any]) -> dict[str, Any]:
    errors = []
    for handle, slide, index in build_report.get("assignments", []):
        if slide is None or slide.get("action") == "preserve" or slide.get("preserve_content"):
            continue
        root = package.root(handle.path)
        for shape in all_shapes(root):
            bodypr = shape.find("./p:txBody/a:bodyPr", NS)
            if bodypr is None:
                continue
            ph = shape_placeholder(shape) or {}
            if ph.get("type") not in ("title", "ctrTitle", "body", "obj", "subTitle"):
                continue
            if bodypr.find("a:normAutofit", NS) is not None or bodypr.find("a:spAutoFit", NS) is not None:
                errors.append(f"slide {index}: auto-fit remains on authored placeholder idx={ph.get('idx')}")
            if bodypr.find("a:noAutofit", NS) is None:
                errors.append(f"slide {index}: authored placeholder idx={ph.get('idx')} lacks explicit noAutofit")
    for fit in build_report.get("fit", []):
        if float(fit.get("shrink_pt", 0)) > 4.0 + 1e-6 or float(fit.get("size_pt", 0)) + 1e-6 < float(fit.get("minimum_pt", 0)):
            errors.append(f"slide {fit.get('slide')} {fit.get('placeholder')}: font floor or 4pt shrink limit violated")
    return {"check": "native noAutofit, minimum font and maximum 4pt reduction", "result": "pass" if not errors else "fail",
            "detail": "; ".join(errors) or "authored placeholders contain explicit noAutofit; font floor and shrink history verified"}


def check_batch_format(package: DeckPackage, build_report: dict[str, Any], domain: str) -> dict[str, Any]:
    if domain != "q9":
        return {"check": "batch title/footer consistency", "result": "pass", "detail": "not Q9; template parts still retained"}
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    errors = []
    for handle, slide, index in build_report.get("assignments", []):
        if slide is None or slide.get("action") == "preserve":
            continue
        root = package.root(handle.path)
        layout = package._layout_for_slide(handle.path) or ""
        if not layout:
            errors.append(f"slide {index}: no inherited layout for batch consistency grouping")
        for shape in all_shapes(root):
            ph = shape_placeholder(shape)
            if not ph:
                continue
            kind = "title" if ph["type"] in ("title", "ctrTitle") else ph["type"]
            if kind not in ("title", "ftr", "sldNum", "dt"):
                continue
            try:
                geometry = package.placeholder_geometry(handle.path, root, shape)
            except (KeyError, ValueError) as exc:
                geometry = direct_geometry(shape)
                errors.append(f"slide {index}: {kind} geometry inheritance unresolved: {exc}")
            groups.setdefault((layout, kind), []).append({"slide": index, "geometry": geometry})
            if kind == "title":
                sizes = [int(node.get("sz")) / 100 for node in shape.findall(".//a:rPr", NS) if node.get("sz")]
                groups[(layout, kind)][-1]["sizes"] = sizes
                run_fonts = [node.get("typeface") for node in shape.findall(".//a:rPr/a:latin", NS)]
                if run_fonts:
                    errors.append(f"slide {index}: title run overrides theme font")
    # Two screen pixels at 96 DPI, expressed in EMU, is the documented tolerance.
    tolerance = 19050
    for (layout, kind), records in groups.items():
        if len(records) < 2:
            continue
        first = records[0]
        for item in records[1:]:
            left, right = first.get("geometry"), item.get("geometry")
            if left is None or right is None:
                if left != right:
                    errors.append(f"slides {first['slide']}/{item['slide']} {kind} boxes differ")
            elif any(abs(left[key] - right[key]) > tolerance for key in ("x", "y", "cx", "cy")):
                errors.append(f"slides {first['slide']}/{item['slide']} {kind} boxes differ by more than 2px")
            if kind == "title" and item.get("sizes") != first.get("sizes"):
                errors.append(f"slides {first['slide']}/{item['slide']} title sizes differ")
    return {"check": "Q9 whole-deck title/footer/page-number geometry, font and theme consistency", "result": "pass" if not errors else "fail",
            "detail": "; ".join(errors) or f"checked {sum(len(v) for v in groups.values())} title/footer/page-number placeholders by inherited layout; tolerance=2px"}


def per_slide_diff(original_path: Path | None, output_package: DeckPackage, spec: dict[str, Any], build_report: dict[str, Any]) -> list[dict[str, Any]]:
    if original_path is None:
        return [{"slide": i, "before": "", "after": s["text"], "notes_after": s["notes"],
                 "changed": True, "reason": "new native slide from deck_spec"}
                for i, s in enumerate(output_package.inspect()["slides"], 1)]
    original = DeckPackage(original_path)
    before = original.inspect()["slides"]
    after = output_package.inspect()["slides"]
    by_output = {index: (handle, slide) for handle, slide, index in build_report.get("assignments", [])}
    result = []
    for index, after_slide in enumerate(after, 1):
        before_slide = before[index - 1] if index <= len(before) else {"text": "", "notes": ""}
        handle, slide = by_output.get(index, (None, None))
        preserved_slide = bool(build_report.get("preserved_slide_xml", {}).get(str(index)))
        result.append({
            "slide": index, "before": before_slide.get("text", ""), "after": after_slide.get("text", ""),
            "notes_before": before_slide.get("notes", ""), "notes_after": after_slide.get("notes", ""),
            "changed": before_slide.get("text") != after_slide.get("text") or before_slide.get("notes") != after_slide.get("notes"),
            "slide_xml_preserved": preserved_slide,
            "reason": (slide or {}).get("edit_reason", "preserved unspecified slide" if preserved_slide else "deck_spec"),
        })
    return result


def pdf_text_roundtrip(pdf_path: Path, inspection: dict[str, Any]) -> dict[str, Any]:
    if not pdf_path.is_file() or not shutil.which("pdftotext"):
        return {"check": "PDF native-text roundtrip", "result": "fail", "detail": "PDF or pdftotext unavailable"}
    try:
        proc = subprocess.run(["pdftotext", str(pdf_path), "-"], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, check=False, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"check": "PDF native-text roundtrip", "result": "fail", "detail": str(exc)}
    if proc.returncode != 0:
        return {"check": "PDF native-text roundtrip", "result": "fail", "detail": proc.stderr.decode("utf-8", "replace")[:300]}
    pages = proc.stdout.decode("utf-8", "replace").split("\f")
    misses = []
    for slide in inspection.get("slides", []):
        # Split native paragraphs before whitespace normalization; joining all
        # bullets into one probe would incorrectly require contiguous PDF text.
        texts = [str(x) for x in slide.get("native_text", []) if normalize_text(x)]
        page_text = normalize_text(pages[slide["slide"] - 1]) if slide["slide"] - 1 < len(pages) else ""
        for shape_text_value in texts[:2]:
            for paragraph in shape_text_value.split("\n"):
                probe = normalize_text(paragraph)
                if len(probe) >= 4 and probe not in page_text:
                    misses.append(f"slide {slide['slide']}: {probe[:50]!r} absent in extracted PDF page")
    return {"check": "PDF native-text roundtrip", "result": "pass" if not misses else "fail",
            "detail": "; ".join(misses) or "authored native text found on matching rendered PDF pages"}
