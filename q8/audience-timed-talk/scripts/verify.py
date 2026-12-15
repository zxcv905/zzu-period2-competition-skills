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

from evidence import evidence_coverage_by_role, evidence_for_slide, normalize_text
from ooxml import A, NS, P, DeckPackage, all_shapes, direct_geometry, shape_placeholder, shape_text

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
            if domain in ("q6", "q8") and str(spec.get("mode", "scratch")) != "edit" and raw_page != index:
                errors.append(f"slide {index}: {domain.upper()} page identity must match authored output order ({index}), got {raw_page}")
        for field in ("role", "claim", "notes", "transition"):
            if not normalize_text(slide.get(field)):
                errors.append(f"slide {index}: {field} is required")
        claim_key = re.sub(r"[^\w\u4e00-\u9fff]+", " ", normalize_text(slide.get("claim")).casefold()).strip()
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
            task_values = constraints.get("task_values", {})
            if tolerance > 0 and (not isinstance(task_values, dict) or "timing_tolerance_seconds" not in task_values):
                errors.append("nonzero timing tolerance is not explicit in task text; deck_spec cannot loosen the fixed talk duration")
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
            page_to_slide = {
                s.get("page", i): s for i, s in enumerate(slides, 1)
                if isinstance(s, dict) and isinstance(s.get("page", i), int)
                and not isinstance(s.get("page", i), bool) and s.get("page", i) > 0
            }
            backup_pages = {page for page, slide in page_to_slide.items() if is_backup(slide)}
            all_pages = set(page_to_slide)

            def page_reference(value: Any) -> int | None:
                if isinstance(value, bool):
                    return None
                if isinstance(value, int):
                    return value
                if isinstance(value, float) and value.is_integer():
                    return int(value)
                if isinstance(value, str) and re.fullmatch(r"[1-9]\d*", value.strip()):
                    return int(value)
                return None

            def evidence_keys(slide: dict[str, Any]) -> set[tuple[str, str]]:
                keys = set()
                for evidence in evidence_for_slide(slide):
                    source = evidence.get("source", evidence.get("file", evidence.get("source_path", "")))
                    quote = normalize_text(evidence.get("quote")).casefold()
                    if source and quote:
                        keys.add((str(source), quote))
                return keys

            for qindex, item in enumerate(qa, 1):
                if not isinstance(item, dict):
                    errors.append(f"qa[{qindex}] must be object")
                    continue
                if not normalize_text(item.get("question")) or not item.get("answer_points"):
                    errors.append(f"qa[{qindex}] needs question and answer_points")
                if not item.get("evidence"):
                    errors.append(f"qa[{qindex}] needs source evidence")
                supporting = page_reference(item.get("supporting_slide"))
                backup = page_reference(item.get("backup_slide"))
                if supporting is None or supporting not in all_pages:
                    errors.append(f"qa[{qindex}] supporting_slide must be an integer referring to an actual authored page")
                if backup is None or backup not in backup_pages:
                    errors.append(f"qa[{qindex}] backup_slide must be an integer referring to a backup page")
                if supporting in all_pages and backup in backup_pages and item.get("evidence"):
                    cited = evidence_keys({"evidence": item.get("evidence")})
                    linked = evidence_keys(page_to_slide[supporting]) | evidence_keys(page_to_slide[backup])
                    if not cited.intersection(linked):
                        errors.append(f"qa[{qindex}] evidence must share at least one exact source quote with its supporting_slide or backup_slide")
            if len(qa) < 8:
                errors.append(f"Q8 requires at least 8 anticipated Q&A items; spec has {len(qa)}")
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
        slots = slide.get("slots", {})
        title = normalize_text(slots.get("title", slide.get("claim")))
        title_shape = None
        body_shape = None
        for shape in all_shapes(root):
            ph = shape_placeholder(shape)
            if ph and ph["type"] in ("title", "ctrTitle") and title_shape is None:
                title_shape = shape
            if ph and ph["type"] in ("body", "obj", "subTitle") and body_shape is None:
                body_shape = shape
        if title_shape is None or normalize_text(title) not in normalize_text(shape_text(title_shape)):
            errors.append(f"slide {index}: title placeholder roundtrip failed")
        body_value = slots.get("body", [])
        expected_body = body_value if isinstance(body_value, list) else [body_value]
        claim = str(slide.get("claim", ""))
        if claim and claim not in str(title) and not any(claim in str(item) for item in expected_body):
            expected_body.insert(0, claim)
        actual_body = normalize_text(shape_text(body_shape)) if body_shape is not None else ""
        if body_shape is None or any(normalize_text(item) not in actual_body for item in expected_body if normalize_text(item)):
            errors.append(f"slide {index}: body placeholder roundtrip failed")
        notes = normalize_text(package.notes_text(handle.path))
        if normalize_text(slide.get("notes")) not in notes:
            errors.append(f"slide {index}: notes roundtrip failed")
        if "Transition: " + normalize_text(slide.get("transition")) not in notes:
            errors.append(f"slide {index}: transition roundtrip failed")
        if spec.get("domain", "q6") == "q6" and "Evidence:" not in notes:
            errors.append(f"slide {index}: source-locator cue missing from speaker notes")
    return {"check": "placeholder, notes, transition and authored-content readback", "result": "pass" if not errors else "fail",
            "detail": "; ".join(errors) or "native placeholder idx/type/name retained; title/body/notes/evidence/transition round-tripped"}


def check_images(package: DeckPackage, build_report: dict[str, Any]) -> dict[str, Any]:
    image_changes = [item for item in build_report.get("changes", []) if "source_ratio" in item]
    errors = []
    for item in image_changes:
        if abs(item["source_ratio"] - item["placed_ratio"]) / item["source_ratio"] > 0.01:
            errors.append(f"slide {item.get('slide')}: image ratio changed")
        media_part = item.get("media_part")
        if media_part not in package.files:
            errors.append(f"slide {item.get('slide')}: embedded media part missing: {media_part}")
        elif item.get("source_sha256") and hashlib.sha256(package.files[media_part]).hexdigest() != item["source_sha256"]:
            errors.append(f"slide {item.get('slide')}: embedded media bytes differ from the supplied source image")
    if build_report.get("mode") != "edit":
        expected = {}
        for item in image_changes:
            if item.get("embed"):
                expected.setdefault(item.get("slide"), set()).add(item["embed"])
        inspection = package.inspect()
        actual = {record["slide"]: {image.get("embed") for image in record.get("images", []) if image.get("embed")}
                  for record in inspection.get("slides", [])}
        for handle, slide, index in build_report.get("assignments", []):
            if slide is None or slide.get("action") == "preserve":
                continue
            if actual.get(index, set()) != expected.get(index, set()):
                errors.append(f"slide {index}: template/sample pictures do not match the image-specific authored evidence set")
    return {"check": "image existence, source-byte identity, aspect contain and per-slide provenance", "result": "pass" if not errors else "fail",
            "detail": "; ".join(errors) or f"checked {len(image_changes)} inserted images; exact source bytes, contain=min(container/image), no unmapped sample pictures"}


def check_batch_format(package: DeckPackage, build_report: dict[str, Any], domain: str) -> dict[str, Any]:
    if domain != "q9":
        return {"check": "batch title/footer consistency", "result": "pass", "detail": "not Q9; template parts still retained"}
    groups: dict[str, list[dict[str, Any]]] = {}
    footer_errors = []
    for handle, slide, index in build_report.get("assignments", []):
        if slide is None or slide.get("action") == "preserve":
            continue
        root = package.root(handle.path)
        layout = package._layout_for_slide(handle.path) or ""
        for shape in all_shapes(root):
            ph = shape_placeholder(shape)
            if not ph:
                continue
            if ph["type"] in ("title", "ctrTitle"):
                sizes = [int(node.get("sz")) / 100 for node in shape.findall(".//a:rPr", NS) if node.get("sz")]
                run_fonts = [node.get("typeface") for node in shape.findall(".//a:rPr/a:latin", NS)]
                if run_fonts:
                    footer_errors.append(f"slide {index}: title run overrides theme font")
                groups.setdefault(layout, []).append({"slide": index, "geometry": direct_geometry(shape), "sizes": sizes})
    mismatches = []
    for layout, titles in groups.items():
        if len(titles) < 2:
            continue
        first = titles[0]
        for item in titles[1:]:
            if item["geometry"] != first["geometry"]:
                mismatches.append(f"slides {first['slide']}/{item['slide']} title boxes differ")
            if item["sizes"] != first["sizes"]:
                mismatches.append(f"slides {first['slide']}/{item['slide']} title sizes differ")
    errors = mismatches + footer_errors
    return {"check": "Q9 batch title geometry/font/theme consistency", "result": "pass" if not errors else "fail",
            "detail": "; ".join(errors) or f"checked {sum(len(v) for v in groups.values())} titles by inherited layout; no theme-font run override"}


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
