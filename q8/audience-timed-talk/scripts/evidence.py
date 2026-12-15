#!/usr/bin/env python3
"""Page-level evidence lookup and non-inferential source validation."""
from __future__ import annotations

import csv
import io
import json
import math
import re
import subprocess
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from caseio import check_deadline, resolve_input_path, subprocess_timeout

A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = {"a": A_NS, "p": P_NS, "r": R_NS}
NUMBER_RE = re.compile(r"(?<![\w.])[-+−]?\d+(?:[.,]\d+)*(?:\s*(?:%|‰|(?:[A-Za-zμΩ]+)(?:/[A-Za-z0-9]+)?))?")


def normalize_text(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def contains_locator(text: Any, locator: Any) -> bool:
    """Match a complete locator label, avoiding Figure 1 vs Figure 10 drift."""
    haystack = normalize_text(text).casefold()
    needle = normalize_text(locator).casefold()
    if not needle:
        return False
    pattern = r"(?<![\w])" + r"\s+".join(re.escape(part) for part in needle.split()) + r"(?![\w])"
    return re.search(pattern, haystack, re.I) is not None


def figure_labels(text: Any, kind: str = "figure") -> set[str]:
    label = r"fig(?:ure)?" if kind == "figure" else r"table"
    return {match.group(0).casefold() for match in re.finditer(
        rf"(?i)\b(?:{label})\s*\.?\s*[A-Za-z]?\d+[A-Za-z]?", normalize_text(text))}


def _pptx_text(path: Path) -> tuple[str, dict[int, str]]:
    pages: dict[int, str] = {}
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        pres = ET.fromstring(archive.read("ppt/presentation.xml"))
        rels = ET.fromstring(archive.read("ppt/_rels/presentation.xml.rels"))
        relmap = {r.get("Id"): r.get("Target") for r in rels}
        for number, slide_id in enumerate(pres.findall(".//p:sldId", NS), 1):
            target = relmap.get(slide_id.get(f"{{{R_NS}}}id"), "")
            clean = target.replace("\\", "/")
            part = "ppt/" + clean.lstrip("/") if not clean.startswith("ppt/") else clean
            part = str(Path(part))
            if part not in names:
                # Presentation targets are normally slides/slideN.xml.
                part = "ppt/" + clean.lstrip("/")
            if part not in names:
                continue
            root = ET.fromstring(archive.read(part))
            text = "\n".join(t.text or "" for t in root.findall(".//a:t", NS))
            pages[number] = text
    return "\n\n".join(pages.values()), pages


def extract_source(path: Path, deadline: float | None = None) -> tuple[str, dict[int, str], str]:
    """Return all text, optional per-page text, and extraction method."""
    check_deadline(deadline, f"source extraction: {path.name}")
    suffix = path.suffix.lower()
    if suffix in (".md", ".txt", ".csv", ".json", ".py", ".xml", ".yaml", ".yml"):
        text = path.read_text(encoding="utf-8-sig", errors="strict")
        return text, {}, "plain_text"
    if suffix == ".pptx":
        text, pages = _pptx_text(path)
        return text, pages, "pptx_native_xml"
    if suffix == ".pdf":
        try:
            proc = subprocess.run(
                ["pdftotext", "-layout", str(path), "-"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
                timeout=subprocess_timeout(deadline, 45),
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError(f"pdftotext unavailable or timed out: {exc}") from exc
        if proc.returncode != 0:
            raise ValueError("pdftotext failed: " + proc.stderr.decode("utf-8", "replace")[:300])
        text = proc.stdout.decode("utf-8", "replace")
        pages = {i: page for i, page in enumerate(text.split("\f"), 1) if page.strip()}
        return text, pages, "pdftotext_layout"
    raise ValueError(f"unsupported source text extraction for {suffix or 'extensionless file'}")


def _flatten_evidence(items: Any) -> list[dict[str, Any]]:
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def evidence_for_slide(slide: dict[str, Any]) -> list[dict[str, Any]]:
    result = _flatten_evidence(slide.get("evidence"))
    slots = slide.get("slots", {})
    if isinstance(slots, dict):
        for image in slots.get("images", []) if isinstance(slots.get("images", []), list) else []:
            if isinstance(image, dict):
                result.extend(_flatten_evidence(image.get("evidence")))
    return result


def validate_evidence(spec: dict[str, Any], spec_path: Path, case_path: Path,
                      deadline: float | None = None) -> tuple[
    list[dict[str, Any]], list[dict[str, Any]], list[dict[str, str]], list[dict[str, str]], list[str]
]:
    """Validate exact quotations and numeric fidelity without judging science.

    Returns flattened evidence, sources, missing_information, uncertainty and
    errors.  The agent remains responsible for scientific interpretation.
    """
    from caseio import source_records

    records = source_records(spec, spec_path, case_path)
    cache: dict[str, tuple[str, dict[int, str], str]] = {}
    flattened: list[dict[str, Any]] = []
    missing: list[dict[str, str]] = []
    uncertainty: list[dict[str, str]] = []
    errors: list[str] = []
    sources: dict[str, dict[str, Any]] = {}
    slides = spec.get("slides", spec.get("outline", []))
    if not isinstance(slides, list):
        slides = []
    for slide_number, slide in enumerate(slides, 1):
        check_deadline(deadline, f"evidence validation for slide {slide_number}")
        if not isinstance(slide, dict):
            errors.append(f"slide {slide_number}: not an object")
            continue
        if slide.get("action") == "preserve" and not slide.get("evidence"):
            # An untouched starting-deck page makes no newly authored claim.
            continue
        evidence = evidence_for_slide(slide)
        if not evidence:
            errors.append(f"slide {slide_number}: evidence/quote/source required")
            missing.append({"field": f"slides[{slide_number - 1}].evidence", "reason": "no page-level source evidence supplied"})
            continue
        quotes_for_page: list[str] = []
        for evidence_number, item in enumerate(evidence, 1):
            quote = normalize_text(item.get("quote"))
            source_value = item.get("source", item.get("file", item.get("source_path", "")))
            page = item.get("page", item.get("source_page"))
            locator = {key: item[key] for key in ("section", "figure", "table", "equation", "field", "row") if item.get(key) not in (None, "")}
            if not quote:
                errors.append(f"slide {slide_number} evidence {evidence_number}: empty quote")
                continue
            if not source_value:
                errors.append(f"slide {slide_number} evidence {evidence_number}: source file missing")
                continue
            record = records.get(str(source_value))
            if record is None:
                # Explicit evidence paths need not be duplicated in sources.
                raw_path = resolve_input_path(str(source_value), spec_path, case_path)
                record = {"id": str(source_value), "path": str(source_value), "resolved_path": str(raw_path)}
            path = Path(record["resolved_path"])
            if not path.is_file():
                errors.append(f"slide {slide_number}: source does not exist: {path}")
                missing.append({"field": f"slides[{slide_number - 1}].evidence.source", "reason": str(path)})
                continue
            key = str(path)
            if key not in cache:
                try:
                    cache[key] = extract_source(path, deadline)
                except (OSError, ValueError, zipfile.BadZipFile, ET.ParseError, UnicodeError) as exc:
                    errors.append(f"source extraction failed for {path}: {exc}")
                    missing.append({"field": "source_extraction", "reason": f"{path}: {exc}"})
                    cache[key] = ("", {}, "failed")
            all_text, page_text, method = cache[key]
            search_space = all_text
            if page not in (None, ""):
                page_int = None
                if isinstance(page, int) and not isinstance(page, bool):
                    page_int = page
                elif isinstance(page, float) and math.isfinite(page) and page.is_integer():
                    page_int = int(page)
                elif isinstance(page, str) and re.fullmatch(r"[1-9]\d*", page.strip()):
                    page_int = int(page.strip())
                if page_int is None or page_int < 1:
                    errors.append(f"slide {slide_number}: page must be a positive integer when supplied; got {page!r}")
                elif page_text:
                    search_space = page_text.get(page_int, "")
                    if not search_space:
                        errors.append(f"slide {slide_number}: source page {page_int} has no extracted text")
            if normalize_text(quote) not in normalize_text(search_space):
                # A page-scoped miss is not silently accepted against another page.
                errors.append(f"slide {slide_number}: quote not found verbatim in {path.name}" + (f" page {page}" if page not in (None, "") else ""))
            for locator_kind in ("section", "figure", "table"):
                locator_value = item.get(locator_kind)
                if locator_value in (None, ""):
                    continue
                in_quote = contains_locator(quote, locator_value)
                in_page = contains_locator(search_space, locator_value)
                if not in_quote and not in_page:
                    errors.append(f"slide {slide_number}: {locator_kind} locator {locator_value!r} not found on the cited source page/quote")
                if locator_kind in ("figure", "table"):
                    labels = figure_labels(quote, locator_kind)
                    if labels and not in_quote:
                        errors.append(f"slide {slide_number}: {locator_kind} locator {locator_value!r} conflicts with label in its quote")
            quotes_for_page.append(quote)
            if page in (None, "") and not any(item.get(key) not in (None, "") for key in ("row", "field")):
                errors.append(f"slide {slide_number}: evidence needs page, row, or field localization in addition to quote")
            if page in (None, "") and not locator:
                errors.append(f"slide {slide_number}: evidence lacks page or section/figure/table/row/field locator")
            flat = dict(item)
            flat.update({"slide": slide_number, "source": str(source_value), "resolved_source": str(path), "quote": quote, "extraction": method})
            flattened.append(flat)
            source_key = str(path)
            source_item = sources.setdefault(source_key, {
                "source": str(source_value), "path": str(path), "extraction": method, "slides": [], "locators": [],
            })
            if slide_number not in source_item["slides"]:
                source_item["slides"].append(slide_number)
            source_item["locators"].append({k: v for k, v in {"page": page, **locator, "quote": quote}.items() if v not in (None, "")})
            if method == "pdftotext_layout":
                uncertainty.append({"item": f"PDF extraction for {path.name}", "reason": "quotation presence is checked, but scanned text/equations may require visual review"})
        # All numbers authored on a page must be present in that page's quotes.
        # Page numbers, durations and layout coordinates are intentionally not
        # scientific claim text and are therefore excluded.
        slots = slide.get("slots", {}) if isinstance(slide.get("slots", {}), dict) else {}
        authored = [slide.get("claim", ""), slots.get("title", ""),
                    slide.get("notes", ""), slide.get("transition", "")]
        body = slots.get("body", [])
        authored.extend(body if isinstance(body, list) else [body])
        combined_quotes = " ".join(quotes_for_page)
        normalized_quotes = normalize_text(combined_quotes).replace("−", "-").replace(",", "")
        for text in authored:
            for match in NUMBER_RE.finditer(normalize_text(text)):
                token = normalize_text(match.group(0)).replace("−", "-")
                parsed = re.fullmatch(r"([-+]?\d[\d.]*)(?:\s*(%|‰|[A-Za-zμΩ]+(?:/[A-Za-z0-9]+)?))?", token)
                supported = False
                if parsed:
                    numeric, unit = parsed.group(1).replace(",", ""), parsed.group(2)
                    # Punctuation grouping and whitespace may vary, but a stated
                    # unit can never be dropped in favour of an unrelated digit.
                    pattern = r"(?<![\w.])" + re.escape(numeric)
                    if unit:
                        pattern += r"\s*" + re.escape(unit) + r"(?![\w/^µμΩ%‰])"
                    else:
                        pattern += r"(?![\w.])"
                    supported = re.search(pattern, normalized_quotes) is not None
                if not supported:
                    errors.append(f"slide {slide_number}: authored number/unit {token!r} absent from page evidence quotes")
    # Q8 answer prompts are scientific text too: apply the same exact-quote and
    # numeric checks rather than treating a backup citation as blanket support.
    qa_items = spec.get("qa", []) if isinstance(spec.get("qa", []), list) else []
    for qa_index, qa_item in enumerate(qa_items, 1):
        if not isinstance(qa_item, dict) or not qa_item.get("evidence"):
            continue
        answers = qa_item.get("answer_points", [])
        sub_spec = {"sources": spec.get("sources", []), "slides": [{
            "role": "qa", "claim": qa_item.get("question", ""),
            "slots": {"title": "", "body": answers},
            "evidence": qa_item.get("evidence", []),
        }]}
        sub_evidence, sub_sources, sub_missing, sub_uncertainty, sub_errors = validate_evidence(sub_spec, spec_path, case_path, deadline)
        errors.extend(f"Q8 qa[{qa_index}] {message}" for message in sub_errors)
        missing.extend({"field": f"qa[{qa_index}].{item['field']}", "reason": item["reason"]} for item in sub_missing)
        uncertainty.extend(sub_uncertainty)
        for item in sub_evidence:
            item["slide"] = f"qa{qa_index}"
            flattened.append(item)
        for source in sub_sources:
            existing = sources.get(source["path"])
            if existing is None:
                sources[source["path"]] = source
            else:
                existing["locators"].extend(source["locators"])
    # Deduplicate diagnostics while retaining stable order.
    errors = list(dict.fromkeys(errors))
    missing = list({(x["field"], x["reason"]): x for x in missing}.values())
    uncertainty = list({(x["item"], x["reason"]): x for x in uncertainty}.values())
    return flattened, list(sources.values()), missing, uncertainty, errors


def evidence_coverage_by_role(slides: list[dict[str, Any]], domain: str) -> list[str]:
    errors: list[str] = []
    aliases = {
        "question": {"question", "问题", "research_question"},
        "method": {"method", "methods", "方法"},
        "results": {"result", "results", "结果"},
        "limitations": {"limitation", "limitations", "局限", "限制"},
    }
    if domain == "q6":
        roles = {str(s.get("role", "")).strip().casefold() for s in slides if isinstance(s, dict)}
        for canonical, choices in aliases.items():
            if not roles.intersection(choices):
                errors.append(f"Q6 required narrative role missing: {canonical}")
        for number, slide in enumerate(slides, 1):
            if slide.get("action") == "preserve":
                continue
            ev = evidence_for_slide(slide)
            if not any(any(item.get(key) not in (None, "") for key in ("section", "figure", "table")) for item in ev):
                errors.append(f"Q6 slide {number}: evidence needs a section, figure, or table locator")
            slots = slide.get("slots", {}) if isinstance(slide.get("slots", {}), dict) else {}
            images = slots.get("images", []) if isinstance(slots.get("images", []), list) else []
            for image_number, image in enumerate(images, 1):
                image_evidence = _flatten_evidence(image.get("evidence")) if isinstance(image, dict) else []
                if not image_evidence:
                    errors.append(f"Q6 slide {number} image {image_number}: image-specific source evidence is required")
                elif not any(any(item.get(key) not in (None, "") for key in ("figure", "table")) for item in image_evidence):
                    errors.append(f"Q6 slide {number} image {image_number}: evidence needs the real source figure or table locator")
    return errors
