#!/usr/bin/env python3
"""Actual LibreOffice PDF export, pdftoppm page rendering and font checks."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from caseio import write_json
from metrics import inspect_png


def _run(command: list[str], timeout: int, env: dict[str, str] | None = None) -> dict[str, Any]:
    try:
        proc = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              check=False, timeout=timeout, env=env)
        return {"returncode": proc.returncode, "stdout": proc.stdout.decode("utf-8", "replace")[-3000:],
                "stderr": proc.stderr.decode("utf-8", "replace")[-3000:]}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"returncode": 127, "stdout": "", "stderr": str(exc)}


def pdf_page_count(path: Path) -> int | None:
    if shutil.which("pdfinfo") and os.environ.get("DECK_ENGINE_DISABLE_PDFINFO") != "1":
        proc = _run(["pdfinfo", str(path)], 20)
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


def font_report(path: Path) -> dict[str, Any]:
    if not shutil.which("pdffonts"):
        return {"checked": False, "all_embedded": False, "detail": "pdffonts unavailable", "fonts": []}
    proc = _run(["pdffonts", str(path)], 30)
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


def export_render(pptx_path: Path, out_dir: Path, expected_pages: int) -> dict[str, Any]:
    report: dict[str, Any] = {"renderer": "LibreOffice+pdftoppm", "pdf": "", "png": [], "checks": []}
    out_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = out_dir / (pptx_path.stem + ".pdf")
    # Do not let a prior successful render masquerade as this run's output:
    # LibreOffice can return 0 while reporting that the source could not load.
    if pdf_path.is_file():
        pdf_path.unlink()
    for stale in out_dir.glob("page-*.png"):
        if re.fullmatch(r"page-\d+\.png", stale.name):
            stale.unlink()
    disabled = os.environ.get("DECK_ENGINE_DISABLE_RENDER") == "1"
    office = shutil.which("libreoffice") or shutil.which("soffice")
    if disabled or not office:
        report["checks"].append({"check": "LibreOffice actual PDF export", "result": "fail",
                                 "detail": "renderer disabled by test hook" if disabled else "LibreOffice executable unavailable"})
        write_json(out_dir / "render_report.json", report)
        return report
    with tempfile.TemporaryDirectory(prefix="deck-lo-profile-") as profile:
        profile_uri = Path(profile).resolve().as_uri()
        command = [office, "--headless", f"-env:UserInstallation={profile_uri}",
                   "--convert-to", "pdf", "--outdir", str(out_dir), str(pptx_path)]
        proc = _run(command, 120)
    report["libreoffice"] = proc
    if proc["returncode"] != 0 or not pdf_path.is_file() or pdf_path.stat().st_size < 100:
        report["checks"].append({"check": "LibreOffice actual PDF export", "result": "fail",
                                 "detail": (proc["stderr"] or proc["stdout"] or "PDF missing")})
        write_json(out_dir / "render_report.json", report)
        return report
    report["pdf"] = pdf_path.name
    report["checks"].append({"check": "LibreOffice actual PDF export", "result": "pass", "detail": pdf_path.name})
    pages = pdf_page_count(pdf_path)
    report["pdf_pages"] = pages
    report["checks"].append({"check": "PPTX/PDF page count", "result": "pass" if pages == expected_pages else "fail",
                             "detail": f"pptx={expected_pages}, pdf={pages}"})
    report["fonts"] = font_report(pdf_path)
    report["checks"].append({"check": "PDF fonts embedded", "result": "pass" if report["fonts"]["all_embedded"] else "fail",
                             "detail": report["fonts"]["detail"]})
    renderer = shutil.which("pdftoppm")
    if not renderer or os.environ.get("DECK_ENGINE_DISABLE_PDFTOPPM") == "1":
        report["checks"].append({"check": "pdftoppm actual page PNG rendering", "result": "fail",
                                 "detail": "pdftoppm unavailable or disabled by test hook"})
        write_json(out_dir / "render_report.json", report)
        return report
    prefix = out_dir / "page"
    proc = _run([renderer, "-png", "-r", "110", str(pdf_path), str(prefix)], 120)
    report["pdftoppm"] = proc
    generated = sorted(path for path in out_dir.glob("page-*.png") if re.fullmatch(r"page-\d+\.png", path.name))
    # Normalize to two digits without hiding renderer errors.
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
    if proc["returncode"] != 0:
        report["checks"].append({"check": "pdftoppm actual page PNG rendering", "result": "fail", "detail": proc["stderr"] or proc["stdout"]})
        write_json(out_dir / "render_report.json", report)
        return report
    stats = []
    for path in pngs:
        try:
            stat = inspect_png(path)
        except Exception as exc:
            stat = {"file": path.name, "nonblank": False, "error": str(exc)}
        stats.append(stat)
    report["png"] = [path.name for path in pngs]
    report["png_inspection"] = stats
    count_ok = len(pngs) == expected_pages == pages
    report["checks"].append({"check": "one actual PNG per slide", "result": "pass" if count_ok else "fail",
                             "detail": f"png={len(pngs)}, pptx={expected_pages}, pdf={pages}"})
    png_ok = bool(stats) and all(item.get("nonblank") and item.get("bytes", 0) > 1000 for item in stats)
    report["checks"].append({"check": "decoded nonblank rendered PNGs", "result": "pass" if png_ok else "fail",
                             "detail": f"decoded={sum(bool(x.get('decoded')) for x in stats)}/{len(stats)}; inspected dimensions and sampled pixels"})
    report["render_complete"] = all(item["result"] == "pass" for item in report["checks"])
    write_json(out_dir / "render_report.json", report)
    return report
