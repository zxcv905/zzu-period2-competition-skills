#!/usr/bin/env python3
"""Actual LibreOffice PDF export, real page rendering and font checks."""
from __future__ import annotations

import importlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from caseio import BudgetExceeded, check_deadline, subprocess_timeout, write_json
from metrics import inspect_png


def _run(command: list[str], timeout: int, env: dict[str, str] | None = None,
         deadline: float | None = None) -> dict[str, Any]:
    try:
        proc = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              check=False, timeout=subprocess_timeout(deadline, timeout), env=env)
        return {"returncode": proc.returncode, "stdout": proc.stdout.decode("utf-8", "replace")[-3000:],
                "stderr": proc.stderr.decode("utf-8", "replace")[-3000:]}
    except (OSError, subprocess.TimeoutExpired, BudgetExceeded) as exc:
        return {"returncode": 127, "stdout": "", "stderr": str(exc)}


def pdf_page_count(path: Path, deadline: float | None = None) -> int | None:
    if shutil.which("pdfinfo") and os.environ.get("DECK_ENGINE_DISABLE_PDFINFO") != "1":
        proc = _run(["pdfinfo", str(path)], 20, deadline=deadline)
        match = re.search(r"(?m)^Pages:\s+(\d+)", proc["stdout"])
        if match:
            return int(match.group(1))
    # Conservative fallback: parse page objects rather than compressed /Count.
    try:
        data = path.read_bytes()
        matches = re.findall(rb"/Type\s*/Page\b(?!s)", data)
        return len(matches) if matches else None
    except OSError:
        return None


def font_report(path: Path, deadline: float | None = None) -> dict[str, Any]:
    if not shutil.which("pdffonts"):
        return {"checked": False, "all_embedded": False, "detail": "pdffonts unavailable", "fonts": []}
    proc = _run(["pdffonts", str(path)], 30, deadline=deadline)
    if proc["returncode"] != 0:
        return {"checked": True, "all_embedded": False, "detail": proc["stderr"] or proc["stdout"], "fonts": []}
    lines = proc["stdout"].splitlines()
    fonts = []
    for line in lines[2:]:
        if not line.strip():
            continue
        match = re.search(r"\s+(yes|no)\s+(yes|no)\s+(yes|no)\s+\d+\s+\d+\s*$", line)
        fonts.append({"description": line.strip(), "embedded": bool(match and match.group(1) == "yes")})
    all_embedded = bool(fonts) and all(font["embedded"] for font in fonts)
    return {"checked": True, "all_embedded": all_embedded, "fonts": fonts,
            "detail": "all listed fonts embedded" if all_embedded else "missing, unembedded, or no listed fonts"}


def _failed(report: dict[str, Any], out_dir: Path, check: str, detail: Any) -> dict[str, Any]:
    report["checks"].append({"check": check, "result": "fail", "detail": str(detail)})
    report["render_complete"] = False
    write_json(out_dir / "render_report.json", report)
    return report


def _normalize_png_names(out_dir: Path) -> list[Path]:
    generated = [path for path in out_dir.glob("page-*.png") if re.fullmatch(r"page-\d+\.png", path.name)]
    generated.sort(key=lambda path: int(re.search(r"-(\d+)\.png$", path.name).group(1)))
    pngs = []
    for index, source in enumerate(generated, 1):
        match = re.search(r"-(\d+)\.png$", source.name)
        number = int(match.group(1)) if match else index
        target = out_dir / f"page-{number:02d}.png"
        if source != target:
            if target.exists():
                target.unlink()
            source.rename(target)
        pngs.append(target)
    return pngs


def _pymupdf_pages(pdf_path: Path, out_dir: Path, deadline: float | None) -> tuple[list[Path], str]:
    """Render actual PDF pages with PyMuPDF; never create placeholder images."""
    module = None
    errors = []
    for name in ("pymupdf", "fitz"):
        try:
            module = importlib.import_module(name)
            break
        except ImportError as exc:
            errors.append(str(exc))
    if module is None:
        raise RuntimeError("pdftoppm unavailable and PyMuPDF is not installed: " + " | ".join(errors))
    document = module.open(str(pdf_path))
    try:
        zoom = 110.0 / 72.0
        for index, page in enumerate(document, 1):
            check_deadline(deadline, f"PyMuPDF page {index} rendering")
            pixmap = page.get_pixmap(matrix=module.Matrix(zoom, zoom), alpha=False)
            pixmap.save(str(out_dir / f"page-{index:02d}.png"))
    finally:
        document.close()
    return _normalize_png_names(out_dir), "PyMuPDF actual page PNG rendering"


def export_render(pptx_path: Path, out_dir: Path, expected_pages: int,
                  deadline: float | None = None, aspect_ratio: float | None = None) -> dict[str, Any]:
    report: dict[str, Any] = {"renderer": "LibreOffice+pdftoppm", "pdf": "", "png": [], "checks": [],
                              "render_complete": False}
    out_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = out_dir / (pptx_path.stem + ".pdf")
    # Do not let a prior successful render masquerade as this run's output.
    if pdf_path.is_file():
        pdf_path.unlink()
    for stale in out_dir.glob("page-*.png"):
        if re.fullmatch(r"page-\d+\.png", stale.name):
            stale.unlink()
    disabled = os.environ.get("DECK_ENGINE_DISABLE_RENDER") == "1"
    office = shutil.which("libreoffice") or shutil.which("soffice")
    if disabled or not office:
        return _failed(report, out_dir, "LibreOffice actual PDF export",
                       "renderer disabled by test hook" if disabled else "LibreOffice executable unavailable")
    try:
        check_deadline(deadline, "LibreOffice PDF export")
    except BudgetExceeded as exc:
        return _failed(report, out_dir, "runtime budget", exc)
    with tempfile.TemporaryDirectory(prefix="deck-lo-profile-") as profile:
        profile_uri = Path(profile).resolve().as_uri()
        command = [office, "--headless", f"-env:UserInstallation={profile_uri}",
                   "--convert-to", "pdf", "--outdir", str(out_dir), str(pptx_path)]
        proc = _run(command, 120, deadline=deadline)
    report["libreoffice"] = proc
    if proc["returncode"] != 0 or not pdf_path.is_file() or pdf_path.stat().st_size < 100:
        return _failed(report, out_dir, "LibreOffice actual PDF export",
                       proc["stderr"] or proc["stdout"] or "PDF missing")
    report["pdf"] = pdf_path.name
    report["checks"].append({"check": "LibreOffice actual PDF export", "result": "pass", "detail": pdf_path.name})
    try:
        check_deadline(deadline, "PDF inspection")
        pages = pdf_page_count(pdf_path, deadline)
        report["pdf_pages"] = pages
        report["checks"].append({"check": "PPTX/PDF page count", "result": "pass" if pages == expected_pages else "fail",
                                 "detail": f"pptx={expected_pages}, pdf={pages}"})
        report["fonts"] = font_report(pdf_path, deadline)
        report["checks"].append({"check": "PDF fonts embedded", "result": "pass" if report["fonts"]["all_embedded"] else "fail",
                                 "detail": report["fonts"]["detail"]})
        check_deadline(deadline, "page PNG rendering")
    except BudgetExceeded as exc:
        return _failed(report, out_dir, "runtime budget", exc)
    renderer = shutil.which("pdftoppm")
    png_check = "pdftoppm actual page PNG rendering"
    if renderer and os.environ.get("DECK_ENGINE_DISABLE_PDFTOPPM") != "1":
        prefix = out_dir / "page"
        proc = _run([renderer, "-png", "-r", "110", str(pdf_path), str(prefix)], 120, deadline=deadline)
        report["pdftoppm"] = proc
        pngs = _normalize_png_names(out_dir)
        report["png"] = [path.name for path in pngs]
        if proc["returncode"] != 0:
            return _failed(report, out_dir, png_check, proc["stderr"] or proc["stdout"])
    else:
        try:
            pngs, png_check = _pymupdf_pages(pdf_path, out_dir, deadline)
            report["renderer"] = "LibreOffice+PyMuPDF"
            report["png"] = [path.name for path in pngs]
            report["checks"].append({"check": png_check, "result": "pass",
                                     "detail": "actual PDF pages rasterized by PyMuPDF after pdftoppm was unavailable/disabled"})
        except Exception as exc:
            return _failed(report, out_dir, png_check if not report["png"] else "runtime budget", exc)
    if not any(item["check"] == png_check for item in report["checks"]):
        report["checks"].append({"check": png_check, "result": "pass", "detail": f"generated {len(pngs)} actual page images"})
    stats = []
    try:
        for path in pngs:
            check_deadline(deadline, f"PNG inspection: {path.name}")
            try:
                stat = inspect_png(path)
            except Exception as exc:
                stat = {"file": path.name, "nonblank": False, "error": str(exc)}
            stats.append(stat)
    except BudgetExceeded as exc:
        report["png_inspection"] = stats
        return _failed(report, out_dir, "runtime budget", exc)
    report["png"] = [path.name for path in pngs]
    report["png_inspection"] = stats
    count_ok = len(pngs) == expected_pages == pages
    report["checks"].append({"check": "one actual PNG per slide", "result": "pass" if count_ok else "fail",
                             "detail": f"png={len(pngs)}, pptx={expected_pages}, pdf={pages}"})
    png_ok = bool(stats) and all(item.get("nonblank") and item.get("bytes", 0) > 1000 for item in stats)
    report["checks"].append({"check": "decoded nonblank rendered PNGs", "result": "pass" if png_ok else "fail",
                             "detail": f"decoded={sum(bool(x.get('decoded')) for x in stats)}/{len(stats)}; inspected dimensions and sampled pixels"})
    if aspect_ratio and aspect_ratio > 0:
        bad_aspect = [item.get("file") for item in stats
                      if not item.get("width") or not item.get("height") or
                      abs((item["width"] / item["height"]) - aspect_ratio) / aspect_ratio > 0.01]
        report["checks"].append({"check": "rendered PNG slide aspect ratio", "result": "fail" if bad_aspect else "pass",
                                 "detail": f"unexpected aspect: {bad_aspect}" if bad_aspect else f"all pages match {aspect_ratio:.6f} within 1%"})
    report["render_complete"] = all(item["result"] == "pass" for item in report["checks"])
    write_json(out_dir / "render_report.json", report)
    return report
