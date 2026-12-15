#!/usr/bin/env python3
"""Run one source-bound chart case and write honest, auditable deliverables.

The script never fills an unknown output-contract field with invented content.
A graph can be present while case_status remains incomplete; callers must resolve
all listed review items before claiming completion.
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
from pathlib import Path
from typing import Any

from chart import (
    ChartError,
    SourceTable,
    ancillary_role,
    build_graph,
    infer_error_column,
    infer_specification,
    parse_number,
    read_delimited,
    render_svg,
    sha256_file,
)
from verify import verify_svg


FIXED_LIST_FIELDS = ("evidence", "verification", "change_log", "missing_information", "uncertainty", "sources")
GENERATED_FILES = (
    "figure.svg", "figure.pdf", "figure.png", "graph.json", "data_map.json",
    "annotation_check.json", "layout_check.json", "source.json", "svg_verification.json",
)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def initial_result(case_id: Any, status: str = "incomplete") -> dict[str, Any]:
    return {
        "case_id": case_id,
        "parse": {"status": "partial", "notes": ["run initialized; validation is not complete"]},
        "case_status": status,
        "artifact": {"editable_source": None, "exports": [], "preview": None},
        "sources": [],
        "evidence": [],
        "verification": [],
        "change_log": [],
        "missing_information": [],
        "uncertainty": [],
    }


def contract_description(case: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    contract = case.get("output_contract", case.get("contract"))
    if contract is None:
        return {}, "case.json has no output_contract; fixed audit fields were written but case-specific fields cannot be verified"
    if isinstance(contract, list):
        fields = {}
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
        fields = contract["fields"]
        if isinstance(fields, dict):
            return dict(fields), None
        return contract_description({"output_contract": fields})
    if isinstance(contract.get("required"), list) and set(contract) <= {"required", "description", "version", "type"}:
        return {str(key): "" for key in contract["required"]}, None
    # In a plain field mapping these are literal contract keys, not schema
    # metadata. The runtime contract requires every original key at the root.
    return dict(contract), None


def source_table_from_records(
    path: Path,
    records: list[dict[str, Any]],
    name: str,
    row_numbers: list[int] | None = None,
    row_convention: str = "source_row is the 1-based record index in the selected JSON array; source_line is null because JSON records have no CSV header line",
) -> SourceTable:
    if not records or not all(isinstance(row, dict) for row in records):
        raise ChartError("JSON table must be a non-empty array of flat objects")
    fields: list[str] = []
    for row in records:
        for key, value in row.items():
            if isinstance(value, (dict, list)):
                raise ChartError("nested JSON cells require an explicit flattening rule")
            if key not in fields:
                fields.append(str(key))
    if not fields:
        raise ChartError("JSON table has no columns")
    rows = [{field: "" if row.get(field) is None else str(row.get(field, "")) for field in fields} for row in records]
    if row_numbers is not None and len(row_numbers) != len(rows):
        raise ChartError("physical row locator count does not match source records")
    return SourceTable(
        name=name, path=str(path), sha256=sha256_file(path), fieldnames=fields, rows=rows,
        row_numbers=row_numbers, line_numbers=[None] * len(rows), row_convention=row_convention,
    )


def read_json_table(path: Path) -> SourceTable:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    candidates: list[tuple[str, list[dict[str, Any]]]] = []
    if isinstance(data, list) and data and all(isinstance(row, dict) for row in data):
        candidates.append(("$", data))
    elif isinstance(data, dict):
        for key in ("rows", "records", "data", "table"):
            value = data.get(key)
            if isinstance(value, list) and value and all(isinstance(row, dict) for row in value):
                candidates.append((f"$.{key}", value))
        if isinstance(data.get("tables"), dict):
            for key, value in data["tables"].items():
                rows = value.get("rows") if isinstance(value, dict) else value
                if isinstance(rows, list) and rows and all(isinstance(row, dict) for row in rows):
                    candidates.append((f"$.tables.{key}", rows))
    if len(candidates) != 1:
        raise ChartError("JSON must contain exactly one recognizable table; otherwise convert the selected source rows to a verified CSV")
    pointer, records = candidates[0]
    return source_table_from_records(path, records, f"{path.stem}:{pointer}")


def read_excel_table(path: Path, task: str) -> SourceTable:
    try:
        import openpyxl  # type: ignore
    except ImportError as exc:
        raise ChartError("openpyxl is unavailable; export the intended Excel sheet as a verified UTF-8 CSV and rerun with --table") from exc
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        named = []
        for name in workbook.sheetnames:
            escaped = re.escape(name)
            contextual_mention = (
                re.search(rf"(?:\b(?:sheet|worksheet)\b|工作表)\s*(?:named\s*)?[:：]?\s*[\"'`]?{escaped}[\"'`]?(?![\w])", task, re.I)
                or re.search(rf"\bfrom\s+[\"'`]?{escaped}[\"'`]?(?![\w])", task, re.I)
            )
            if contextual_mention:
                named.append(name)
        if len(workbook.sheetnames) > 1 and len(named) != 1:
            raise ChartError(f"select one Excel sheet explicitly; available sheets: {', '.join(workbook.sheetnames)}")
        sheet = workbook[named[0] if named else workbook.sheetnames[0]]
        values = list(sheet.iter_rows(values_only=True))
        if not values:
            raise ChartError("Excel sheet is empty")
        fields = [str(value).strip() if value is not None else "" for value in values[0]]
        if any(not field for field in fields) or len(set(fields)) != len(fields):
            raise ChartError("Excel header must contain non-empty, unique column names")
        records = []
        physical_rows = []
        for worksheet_row, row in enumerate(values[1:], start=2):
            if any(value is not None and str(value).strip() for value in row):
                records.append({field: row[index] if index < len(row) else None for index, field in enumerate(fields)})
                physical_rows.append(worksheet_row)
        return source_table_from_records(
            path, records, f"{path.stem}:{sheet.title}", row_numbers=physical_rows,
            row_convention="source_row is the physical 1-based XLSX worksheet row; source_line is null because the source is not delimited text",
        )
    finally:
        workbook.close()


def embedded_table(case_path: Path, case: dict[str, Any]) -> SourceTable | None:
    candidates: list[tuple[str, list[dict[str, Any]]]] = []

    def visit(value: Any, pointer: str, depth: int) -> None:
        if depth > 4:
            return
        if isinstance(value, dict):
            for key, child in value.items():
                visit(child, f"{pointer}.{key}", depth + 1)
        elif isinstance(value, list) and value and all(isinstance(row, dict) for row in value):
            if all(not any(isinstance(cell, (dict, list)) for cell in row.values()) for row in value):
                candidates.append((pointer, value))

    for key in ("tables", "datasets", "data"):
        if key in case:
            visit(case[key], f"$.{key}", 0)
    plausible = []
    for pointer, records in candidates:
        probe = SourceTable("probe", str(case_path), "", list(dict.fromkeys(k for row in records for k in row)), [])
        probe.rows = [{field: str(row.get(field, "")) for field in probe.fieldnames} for row in records]
        from chart import numeric_columns
        if numeric_columns(probe, include_ancillary=True):
            plausible.append((pointer, records))
    if len(plausible) == 1:
        pointer, records = plausible[0]
        return source_table_from_records(case_path, records, f"case.json:{pointer}")
    return None


def resolve_table(case_path: Path, case: dict[str, Any], task: str, explicit: str | None) -> SourceTable:
    if explicit:
        path = Path(explicit).expanduser().resolve()
        if not path.is_file():
            raise ChartError(f"selected table does not exist: {path}")
        if path.suffix.lower() in (".csv", ".tsv"):
            return read_delimited(path)
        if path.suffix.lower() == ".json":
            return read_json_table(path)
        if path.suffix.lower() in (".xlsx", ".xlsm"):
            return read_excel_table(path, task)
        raise ChartError("--table accepts a verified CSV, TSV, JSON table or XLSX file")
    found: dict[str, Path] = {}

    def add_path(value: Any) -> None:
        if not isinstance(value, str) or not re.search(r"\.(?:csv|tsv|json|xlsx|xlsm)$", value, re.I):
            return
        candidate = Path(value)
        if not candidate.is_absolute():
            candidate = case_path.parent / candidate
        candidate = candidate.resolve()
        if candidate.is_file() and candidate != case_path.resolve():
            found[str(candidate)] = candidate

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)
        else:
            add_path(value)

    walk(case)
    for path in sorted(case_path.parent.iterdir()):
        if path.is_file() and path.suffix.lower() in (".csv", ".tsv", ".xlsx", ".xlsm"):
            found[str(path.resolve())] = path.resolve()
    candidates = list(found.values())
    mentioned = [path for path in candidates if path.name.lower() in task.lower()]
    if len(mentioned) == 1:
        candidates = mentioned
    if len(candidates) == 1:
        return resolve_table(case_path, case, task, str(candidates[0]))
    if not candidates:
        inline = embedded_table(case_path, case)
        if inline is not None:
            return inline
        raise ChartError("no machine-readable source table found; transcribe only source-verified cells to CSV and pass --table")
    raise ChartError("multiple source tables are available; select the intended one with --table: " + ", ".join(path.name for path in candidates))


def discover_font(requested: str | None = None) -> tuple[str, dict[str, Any]]:
    candidates = [requested] if requested else []
    candidates += ["Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Zen Hei", "Microsoft YaHei", "SimHei", "DejaVu Sans"]
    available = ""
    error = None
    if shutil.which("fc-list"):
        result = subprocess.run(["fc-list", ":lang=zh", "family"], capture_output=True, text=True, timeout=20)
        available = result.stdout
        if result.returncode != 0:
            error = result.stderr.strip()
    else:
        error = "fc-list is unavailable"
    normalized_available = available.lower()
    selected = None
    for candidate in candidates:
        if candidate and candidate.lower() in normalized_available:
            selected = candidate
            break
    if selected is None and not requested:
        families = [part.strip() for line in available.splitlines() for part in line.split(",") if part.strip()]
        if families:
            selected = families[0]
    if selected is None and requested and shutil.which("fc-list"):
        all_fonts = subprocess.run(["fc-list", "family"], capture_output=True, text=True, timeout=20).stdout.lower()
        if requested.lower() in all_fonts:
            selected = requested
    if selected is None:
        selected = "DejaVu Sans"
    substituted = bool(requested and selected != requested)
    record = {
        "check": "font availability",
        "requested": requested,
        "selected": selected,
        "substitution": substituted,
        "cjk_font_detected": bool(available.strip()),
        "result": "needs_review" if substituted or error else "pass",
        "detail": error or ("requested font was substituted; verify glyph coverage and dimensions" if substituted else "font selected from the runtime font registry"),
    }
    return selected, record


def parse_canvas(task: str, explicit: str | None) -> tuple[int, int] | None:
    task_raw = None
    match = re.search(r"(?:canvas|figure\s+size|image\s+size|dimensions?|画布|尺寸)[^\n]{0,60}?(\d{2,5})\s*[×xX*]\s*(\d{2,5})\s*(px|像素|mm|cm)?", task, re.I)
    if match:
        if match.group(3) and match.group(3).lower() in ("mm", "cm"):
            raise ChartError("physical canvas units require an explicit conversion and export specification; automated pixel inference is not allowed")
        task_raw = f"{match.group(1)}x{match.group(2)}"
    raw = task_raw or explicit
    if explicit and task_raw:
        explicit_match = re.fullmatch(r"\s*(\d{1,5})\s*[×xX*]\s*(\d{1,5})\s*(?:px|像素)?\s*", explicit, re.I)
        if not explicit_match or f"{explicit_match.group(1)}x{explicit_match.group(2)}" != task_raw:
            raise ChartError("CLI canvas conflicts with the task-required canvas; the task requirement must take precedence")
    if raw is None:
        return None
    match = re.fullmatch(r"\s*(\d{1,5})\s*[×xX*]\s*(\d{1,5})\s*(?:px|像素)?\s*", raw, re.I)
    if not match:
        raise ChartError("--canvas must have the form WIDTHxHEIGHT, for example 600x400")
    width, height = int(match.group(1)), int(match.group(2))
    if not (100 <= width <= 10000 and 100 <= height <= 10000):
        raise ChartError("canvas dimensions must be between 100 and 10000 pixels")
    return width, height


def requested_aspect_ratio(task: str) -> float | None:
    ratio = re.search(r"(?:aspect\s+ratio|纵横比|宽高比)\s*[:：]?\s*(\d+(?:\.\d+)?)\s*[:：]\s*(\d+(?:\.\d+)?)", task, re.I)
    if not ratio:
        return None
    numerator, denominator = float(ratio.group(1)), float(ratio.group(2))
    if numerator <= 0 or denominator <= 0:
        raise ChartError("aspect-ratio components must be positive")
    return numerator / denominator


def parse_dpi(task: str, explicit: int | None) -> int:
    if explicit is not None:
        dpi = explicit
    else:
        match = re.search(r"(?:^|\D)(\d{2,4})\s*dpi(?:\D|$)", task, re.I)
        dpi = int(match.group(1)) if match else 200
    if not 50 <= dpi <= 1200:
        raise ChartError("raster DPI must be between 50 and 1200")
    return dpi


def check_unsupported_formats(task: str) -> None:
    if re.search(r"\b(?:TIFF?|EPS)\b|矢量\s*EPS", task, re.I):
        raise ChartError("the task mentions EPS/TIFF output, which this minimal exporter does not generate; use the source-specific fallback and verify that format")


def export_artifacts(svg_path: Path, out: Path, output_size: tuple[int, int] | None = None, dpi: int = 200) -> tuple[list[str], list[dict[str, Any]]]:
    exports: list[str] = []
    checks: list[dict[str, Any]] = []
    pdf_path, png_path = out / "figure.pdf", out / "figure.png"
    try:
        import cairosvg  # type: ignore
        cairosvg.svg2pdf(url=str(svg_path), write_to=str(pdf_path))
        png_options = {"output_width": output_size[0], "output_height": output_size[1]} if output_size else {"scale": dpi / 96}
        cairosvg.svg2png(url=str(svg_path), write_to=str(png_path), dpi=dpi, **png_options)
        checks.append({"check": "SVG export", "result": "pass", "renderer": "cairosvg", "raster_dpi": dpi, "requested_pixels": output_size})
    except (ImportError, ModuleNotFoundError):
        if shutil.which("libreoffice"):
            with tempfile.TemporaryDirectory(prefix="source-chart-lo-") as profile:
                command = [
                    "libreoffice", f"-env:UserInstallation={Path(profile).as_uri()}", "--headless",
                    "--convert-to", "pdf", "--outdir", str(out), str(svg_path),
                ]
                result = subprocess.run(command, capture_output=True, text=True, timeout=90)
                checks.append({
                    "check": "SVG to PDF export", "result": "pass" if result.returncode == 0 and pdf_path.is_file() else "fail",
                    "renderer": "libreoffice", "detail": (result.stdout + result.stderr).strip()[-1200:],
                })
            if pdf_path.is_file() and shutil.which("pdftoppm"):
                result = subprocess.run(["pdftoppm", "-singlefile", "-r", str(dpi), "-png", str(pdf_path), str(out / "figure")], capture_output=True, text=True, timeout=90)
                checks.append({"check": "PDF to PNG render", "result": "pass" if result.returncode == 0 and png_path.is_file() else "fail", "renderer": "pdftoppm", "raster_dpi": dpi, "detail": result.stderr.strip()[-800:]})
            elif pdf_path.is_file():
                checks.append({"check": "PDF to PNG render", "result": "fail", "detail": "pdftoppm unavailable"})
        else:
            checks.append({"check": "SVG export", "result": "fail", "detail": "neither cairosvg nor libreoffice is available"})
    except Exception as exc:
        checks.append({"check": "SVG export", "result": "fail", "renderer": "cairosvg", "detail": f"{type(exc).__name__}: {exc}"})
    if output_size and png_path.is_file():
        try:
            from PIL import Image  # type: ignore
            with Image.open(png_path) as image:
                if image.size != output_size:
                    resized = image.resize(output_size, Image.Resampling.LANCZOS)
                    resized.save(png_path, dpi=(dpi, dpi))
                    checks.append({"check": "requested PNG pixel dimensions", "result": "pass", "method": "Pillow Lanczos resample of the real PDF render", "width": output_size[0], "height": output_size[1]})
        except ImportError:
            checks.append({"check": "requested PNG pixel dimensions", "result": "fail", "detail": "Pillow is required to match exact requested pixels with the LibreOffice fallback"})
        except Exception as exc:
            checks.append({"check": "requested PNG pixel dimensions", "result": "fail", "detail": f"{type(exc).__name__}: {exc}"})
    for path in (pdf_path, png_path):
        if path.is_file() and path.stat().st_size > 1000:
            exports.append(path.name)
    if pdf_path.exists() and pdf_path.read_bytes()[:4] != b"%PDF":
        checks.append({"check": "PDF signature", "result": "fail"})
    if png_path.exists():
        try:
            raw = png_path.read_bytes()
            width, height = struct.unpack(">II", raw[16:24])
            dimensions_ok = output_size is None or (width, height) == output_size
            checks.append({"check": "PNG dimensions and size", "result": "pass" if dimensions_ok and width > 0 and height > 0 and len(raw) > 1024 else "fail", "width": width, "height": height, "requested": output_size, "bytes": len(raw)})
            try:
                from PIL import Image  # type: ignore
                with Image.open(png_path) as image:
                    sample = image.convert("RGB")
                    sample.thumbnail((240, 240))
                    colors = sample.getcolors(maxcolors=240 * 240)
                    nonblank = colors is None or len(colors) > 1
                    checks.append({"check": "rendered preview is non-blank", "result": "pass" if nonblank else "fail", "method": "Pillow RGB color-count sample"})
            except ImportError:
                checks.append({"check": "rendered preview pixel inspection", "result": "needs_review", "detail": "Pillow unavailable; file size alone cannot establish non-blank content"})
        except Exception as exc:
            checks.append({"check": "PNG readability", "result": "fail", "detail": f"{type(exc).__name__}: {exc}"})
    if pdf_path.exists() and shutil.which("pdffonts"):
        result = subprocess.run(["pdffonts", str(pdf_path)], capture_output=True, text=True, timeout=20)
        embedding = re.findall(r"\s+(yes|no)\s+(?:yes|no)\s+(?:yes|no)\s+\d+\s+\d+\s*$", result.stdout, re.M)
        checks.append({"check": "PDF font embedding", "result": "pass" if embedding and all(item == "yes" for item in embedding) else "needs_review", "detail": "pdffonts reports all listed fonts embedded" if embedding and all(item == "yes" for item in embedding) else result.stdout[-1200:]})
    elif pdf_path.exists():
        checks.append({"check": "PDF font embedding", "result": "needs_review", "detail": "pdffonts is unavailable; embedding cannot be certified"})
    return exports, checks


def annotation_checks(graph: dict[str, Any], table: SourceTable, layout: dict[str, Any], task: str = "") -> list[dict[str, Any]]:
    def has_unit(text: str) -> bool:
        return bool(re.search(r"\([^)]{1,30}\)|\[[^]]{1,30}\]|%|／|/", text))
    x_ok = has_unit(graph["x_label"]) or not layout["numeric_x"]
    y_ok = has_unit(graph["y_label"])
    checks = [
        {"check": "axis labels and units", "result": "pass" if x_ok and y_ok else "needs_review", "detail": "categorical x-axis identified; numeric axes still need a source-supported unit or an explicit dimensionless statement" if x_ok and not y_ok else "numeric axes need source-supported units; no unit is inferred" if not (x_ok and y_ok) else "axis labels preserve source units or categorical meaning"},
        {"check": "tick scale and finite values", "result": next(item["result"] for item in layout["checks"] if item["check"] == "finite y domain"), "detail": "numeric scale is computed from unmodified parsed source values"},
        {"check": "legend to series correspondence", "result": "fail" if len(graph["series"]) != len({series["name"] for series in graph["series"]}) or layout["legend_entries"] != len(graph["series"]) else next(item["result"] for item in layout["checks"] if item["check"] == "all series appear in legend"), "series_count": len(graph["series"]), "rendered_legend_entries": layout["legend_entries"]},
    ]
    if graph["error_column"]:
        known = graph["error_meaning"] in ("SEM", "SD", "95% CI")
        units_ok = graph.get("error_unit_status") == "match"
        checks.append({"check": "error-bar meaning and units", "result": "pass" if known and units_ok else "needs_review", "column": graph["error_column"], "meaning": graph["error_meaning"], "unit_status": graph.get("error_unit_status"), "detail": "error meaning and units must be explicit and compatible with the y column"})
    else:
        checks.append({"check": "error-bar meaning", "result": "not_applicable", "detail": "no error column selected; no error bars are drawn"})
    requested = {
        "significance": bool(re.search(r"significan|p[- ]?value|显著", task, re.I)),
        "n": bool(re.search(r"sample[\s_-]*size|样本量|\bn\s*(?:=|annotation|label)", task, re.I)),
    }
    for role, label in (("significance", "significance annotations"), ("n", "sample-size annotations")):
        columns = [column for column in table.fieldnames if ancillary_role(column) == role]
        if columns:
            checks.append({"check": label, "result": "needs_review", "columns": columns, "detail": "source values are retained in data_map.json but their requested visual placement requires source-specific review"})
        elif requested[role]:
            checks.append({"check": label, "result": "needs_review", "columns": [], "detail": "the task requests this annotation but no supporting source column was identified; none was invented"})
        else:
            checks.append({"check": label, "result": "not_applicable"})
    return checks


def evidence_records(graph: dict[str, Any]) -> list[dict[str, Any]]:
    return [{
        "claim": f"{item['mark']} maps {item['y_column']}={item['y_raw']} at {item['x_column']}={item['x_raw']}",
        "source": item["source_path"], "table": item["table"], "source_row": item["source_row"], "source_line": item["source_line"],
        "x_column": item["x_column"], "y_column": item["y_column"], "x_raw": item["x_raw"], "y_raw": item["y_raw"],
        "source_sha256": item["source_sha256"],
    } for item in graph["data_map"]]


def expected_kind(prototype: Any) -> str | None:
    if isinstance(prototype, dict) and "type" in prototype:
        schema_type = prototype["type"]
        if isinstance(schema_type, list):
            return "union:" + ",".join(map(str, schema_type))
        return {"string": "string", "array": "array", "object": "object", "boolean": "boolean", "number": "number", "integer": "integer", "null": "null"}.get(schema_type, "unknown")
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
    if prototype is None:
        return None
    return "unknown"


def accepts_type(value: Any, prototype: Any) -> bool:
    kind = expected_kind(prototype)
    if kind is None:
        return True
    if kind and kind.startswith("union:"):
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
    kind = expected_kind(prototype)
    return {"string": "", "array": [], "object": {}, "boolean": False, "number": None, "integer": None, "null": None}.get(kind, None)


def contract_value(key: str, prototype: Any, result: dict[str, Any], graph: dict[str, Any], status: str) -> tuple[Any, bool]:
    normalized = re.sub(r"[^a-z0-9]", "", key.lower())
    values = {
        "caseid": result["case_id"], "casestatus": status, "status": status,
        "parse": result["parse"], "artifact": result["artifact"],
        "editablesource": result["artifact"]["editable_source"], "sourcefile": result["artifact"]["editable_source"], "svg": result["artifact"]["editable_source"],
        "exports": result["artifact"]["exports"], "exportfiles": result["artifact"]["exports"],
        "preview": result["artifact"]["preview"], "pdf": "figure.pdf" if "figure.pdf" in result["artifact"]["exports"] else None,
        "png": "figure.png" if "figure.png" in result["artifact"]["exports"] else None,
        "datamap": graph["data_map"], "datamapfile": "data_map.json" if graph["data_map"] else None,
        "annotationcheck": result.get("annotation_check"), "annotationchecks": result.get("annotation_check"),
        "sources": result["sources"], "source": result["sources"], "evidence": result["evidence"],
        "verification": result["verification"], "checks": result["verification"],
        "changelog": result["change_log"], "missinginformation": result.get("missing_information", []),
        "uncertainty": result["uncertainty"], "title": graph["title"], "charttype": graph["chart_type"],
        "xlabel": graph["x_label"], "ylabel": graph["y_label"],
    }
    if normalized not in values:
        return None, False
    value = values[normalized]
    if value is None:
        return None, True
    if expected_kind(prototype) == "string" and not isinstance(value, str):
        if normalized == "datamap":
            value = "data_map.json" if graph["data_map"] else ""
        elif normalized in ("annotationcheck", "annotationchecks"):
            value = "annotation_check.json" if result.get("annotation_check") is not None else ""
        else:
            value = json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else str(value)
    elif expected_kind(prototype) == "object" and not isinstance(value, dict) and value is not None:
        if normalized in ("datamap", "annotationcheck", "annotationchecks"):
            value = {"file": "data_map.json" if normalized == "datamap" else "annotation_check.json"}
        elif normalized in ("editablesource", "sourcefile", "svg", "preview", "pdf", "png"):
            value = {"path": value}
    return value, True


def apply_contract(case: dict[str, Any], result: dict[str, Any], graph: dict[str, Any], status: str, overrides: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, str]]]:
    fields, contract_error = contract_description(case)
    missing = []
    # Contract serialization must never change the source used to fill later keys.
    # In particular, a string-typed ``artifact`` must not break editable_source.
    contract_input = copy.deepcopy(result)
    if contract_error:
        missing.append({"field": "output_contract", "reason": contract_error})
    for key, prototype in fields.items():
        value, known = contract_value(key, prototype, contract_input, graph, status)
        if key in overrides:
            value, known = overrides[key], True
        type_ok = accepts_type(value, prototype)
        if not type_ok:
            missing.append({"field": key, "reason": f"contract type mismatch: observed {type(value).__name__}; a verified value of the declared type is required"})
            value = placeholder(prototype)
        elif not known or value is None or (isinstance(value, str) and not value.strip() and expected_kind(prototype) == "string"):
            missing.append({"field": key, "reason": "no source-verified value was supplied for this output_contract field"})
            value = placeholder(prototype) if value is None else value
        result[key] = value
    return result, missing


def finalize_contract(case: dict[str, Any], result: dict[str, Any], graph: dict[str, Any], status: str, overrides: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Build a contract-typed output view without corrupting canonical run state."""
    canonical = copy.deepcopy(result)
    existing = canonical.get("missing_information", [])
    existing = copy.deepcopy(existing) if isinstance(existing, list) else []
    probe = copy.deepcopy(canonical)
    probe, missing = apply_contract(case, probe, graph, status, overrides)
    canonical["missing_information"] = existing + [item for item in missing if item not in existing]
    projected = copy.deepcopy(canonical)
    projected, _ = apply_contract(case, projected, graph, status, overrides)
    return projected, missing


def empty_graph() -> dict[str, Any]:
    return {"title": "", "chart_type": "", "x_label": "", "y_label": "", "data_map": [], "series": []}


def run(args: argparse.Namespace) -> int:
    case_path = Path(args.case).resolve()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    # One output directory is one case. Remove only known generated files so a
    # blocked rerun cannot accidentally reuse a previous case's figure/export.
    for name in GENERATED_FILES:
        target = out / name
        if target.is_file() or target.is_symlink():
            target.unlink()
    try:
        case = json.loads(case_path.read_text(encoding="utf-8-sig"))
        if not isinstance(case, dict):
            raise ChartError("case.json root must be an object")
    except Exception as exc:
        result = initial_result(None, "blocked")
        result["parse"] = {"status": "failed", "notes": [f"case.json: {type(exc).__name__}: {exc}"]}
        result["missing_information"] = [{"field": "case.json", "reason": "input is missing, unreadable or not a JSON object"}]
        write_json(out / "result.json", result)
        print(json.dumps({"status": "blocked", "reason": "case.json unreadable", "result": str(out / 'result.json')}, ensure_ascii=False))
        return 2
    case_id = case.get("case_id", case.get("id"))
    result = initial_result(case_id)
    initial_view, _ = finalize_contract(case, result, empty_graph(), "incomplete", {})
    write_json(out / "result.json", initial_view)
    task_path = Path(args.task).resolve() if args.task else case_path.parent / "task.md"
    try:
        if case_id in (None, ""):
            raise ChartError("case_id is missing")
        if not task_path.is_file():
            raise ChartError("task.md is missing; task-specific format, canvas and annotation requirements cannot be verified")
        task = task_path.read_text(encoding="utf-8-sig")
        check_unsupported_formats(task)
        canvas = parse_canvas(task, args.canvas)
        aspect_ratio = requested_aspect_ratio(task)
        dpi = parse_dpi(task, args.dpi)
        table = resolve_table(case_path, case, task, args.table)
        result["parse"] = {"status": "ok", "notes": [f"loaded {len(table.rows)} source rows from {table.name}"]}
        result["sources"] = [table.source_record()]
        if args.chart_type or args.x or args.y:
            if not args.x or not args.y:
                raise ChartError("explicit chart construction requires --x and at least one --y")
            spec = {
                "chart_type": args.chart_type or "bar", "x_column": args.x, "y_columns": args.y,
                "series_column": args.series, "error_column": args.error_column,
            }
            if spec["error_column"] is None:
                spec["error_column"] = infer_error_column(table, task)
        else:
            spec = infer_specification(table, task)
        graph = build_graph(
            table=table, chart_type=spec["chart_type"], x_column=spec["x_column"], y_columns=spec["y_columns"],
            series_column=spec.get("series_column"), error_column=spec.get("error_column"),
            title=args.title, x_label=args.x_label, y_label=args.y_label,
        )
        write_json(out / "graph.json", graph)
        write_json(out / "data_map.json", graph["data_map"])
        write_json(out / "source.json", [table.source_record()])
        font, font_check = discover_font(args.font)
        chart_text = json.dumps({key: graph[key] for key in ("title", "x_label", "y_label")}, ensure_ascii=False)
        chart_text += "".join(point["x_raw"] for series in graph["series"] for point in series["points"])
        if re.search(r"[\u3400-\u9fff]", chart_text) and not font_check["cjk_font_detected"]:
            font_check["result"] = "needs_review"
            font_check["detail"] = "CJK text is present but no CJK font was detected; glyph coverage must be resolved before completion"
        svg, layout = render_svg(graph, font, canvas)
        if aspect_ratio is not None:
            actual_ratio = layout["output_canvas"]["width"] / layout["output_canvas"]["height"]
            layout["checks"].append({"check": "requested aspect ratio", "required": aspect_ratio, "actual": actual_ratio, "result": "pass" if math.isclose(actual_ratio, aspect_ratio, rel_tol=1e-6) else "fail"})
        svg_path = out / "figure.svg"
        svg_path.write_text(svg, encoding="utf-8", newline="\n")
        write_json(out / "layout_check.json", layout)
        svg_checks = verify_svg(graph, table, svg_path, layout)
        write_json(out / "svg_verification.json", {
            "status": "fail" if any(item["result"] == "fail" for item in svg_checks) else "pass",
            "checks": svg_checks,
        })
        annotations = annotation_checks(graph, table, layout, task)
        result["annotation_check"] = annotations
        write_json(out / "annotation_check.json", annotations)
        exports, export_checks = export_artifacts(svg_path, out, canvas, dpi)
        preview = "figure.png" if "figure.png" in exports else "figure.pdf" if "figure.pdf" in exports else None
        result["artifact"] = {"editable_source": "figure.svg", "exports": exports, "preview": preview}
        result["evidence"] = evidence_records(graph)
        result["verification"] = [font_check, *layout["checks"], *svg_checks, *export_checks,
            {"check": "data-map cardinality", "result": "pass" if len(graph["data_map"]) == sum(len(series["points"]) for series in graph["series"]) else "fail", "mapped_marks": len(graph["data_map"])},
            {"check": "source-file hash recorded", "result": "pass" if len(table.sha256) == 64 else "fail", "sha256": table.sha256},
        ]
        result["change_log"] = [{"file": "figure.svg", "change": "created editable source-bound chart", "reason": f"{len(graph['data_map'])} marks linked to {table.name}"}]
        if graph["omitted_rows"]:
            result["uncertainty"].append({"issue": "nonnumeric or incomplete rows were not imputed", "rows": graph["omitted_rows"]})
        if not args.title:
            result["uncertainty"].append({"issue": "title is descriptive rather than source-supplied", "action": "replace only if the source or task provides a more specific title"})
        try:
            overrides = json.loads(Path(args.contract_values).read_text(encoding="utf-8")) if args.contract_values else {}
            if not isinstance(overrides, dict):
                raise ChartError("--contract-values must contain a JSON object keyed by output_contract field")
        except Exception:
            result["parse"]["status"] = "partial"
            raise
        _, provisional_missing = finalize_contract(case, result, graph, "incomplete", overrides)
        blocking = [item for item in result["verification"] if item["result"] == "fail"]
        reviews = [item for item in result["verification"] if item["result"] == "needs_review"]
        reviews += [item for item in annotations if item["result"] in ("needs_review", "fail")]
        status = "complete" if not (provisional_missing or blocking or reviews or graph["omitted_rows"]) and preview else "incomplete"
        result["case_status"] = status
        result["parse"]["notes"].append(f"case_status={status}; unresolved contract fields={len(provisional_missing)}, failed checks={len(blocking)}, review checks={len(reviews)}")
        final_result, _ = finalize_contract(case, result, graph, status, overrides)
        write_json(out / "result.json", final_result)
        print(json.dumps({"status": status, "case_id": case_id, "marks": len(graph["data_map"]), "exports": exports, "review_items": len(reviews), "missing_contract_fields": len(provisional_missing), "result": str(out / 'result.json')}, ensure_ascii=False))
        return 0 if status == "complete" else 3
    except Exception as exc:
        result["parse"] = dict(result.get("parse", {"status": "partial", "notes": []}))
        # A semantic/rendering failure after a successful parse is not a parse
        # failure. Override-file syntax errors set partial explicitly below.
        if result["parse"].get("status") != "ok":
            result["parse"]["status"] = "partial" if result.get("sources") else "failed"
        result["parse"].setdefault("notes", []).append(f"{type(exc).__name__}: {exc}")
        svg_exists = (out / "figure.svg").is_file()
        has_partial = bool(svg_exists or result.get("evidence") or result.get("artifact", {}).get("exports"))
        if svg_exists:
            exports = [name for name in ("figure.pdf", "figure.png") if (out / name).is_file()]
            result["artifact"] = {"editable_source": "figure.svg", "exports": exports, "preview": "figure.png" if "figure.png" in exports else "figure.pdf" if "figure.pdf" in exports else None}
        status = "incomplete" if has_partial else "blocked"
        result["case_status"] = status
        existing_missing = result.get("missing_information", [])
        if not isinstance(existing_missing, list):
            existing_missing = []
        result["missing_information"] = existing_missing + [{"field": "chart_workflow", "reason": str(exc)}]
        graph_for_contract = graph if "graph" in locals() and isinstance(graph, dict) else empty_graph()
        final_result, _ = finalize_contract(case, result, graph_for_contract, status, {})
        write_json(out / "result.json", final_result)
        print(json.dumps({"status": status, "case_id": case_id, "reason": str(exc), "result": str(out / 'result.json')}, ensure_ascii=False))
        return 3 if has_partial else 2


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--case", required=True, help="case.json for exactly one case")
    p.add_argument("--task", help="task.md; defaults to the case.json sibling")
    p.add_argument("--out", required=True, help="output directory for this case")
    p.add_argument("--table", help="explicit source-verified CSV/TSV/JSON/XLSX table")
    p.add_argument("--chart-type", choices=("bar", "line", "scatter"))
    p.add_argument("--x", help="exact x source column")
    p.add_argument("--y", action="append", help="exact y source column; repeat for multiple series")
    p.add_argument("--series", help="exact categorical series column; use with one --y")
    p.add_argument("--error-column", help="existing SD/SEM/95%% CI column; never calculated or renamed implicitly")
    p.add_argument("--title")
    p.add_argument("--x-label")
    p.add_argument("--y-label")
    p.add_argument("--font", help="requested font; substitutions are reported")
    p.add_argument("--canvas", help="exact output canvas WIDTHxHEIGHT in pixels; task requirements take precedence when parsed")
    p.add_argument("--dpi", type=int, help="raster export DPI, 50-1200; task text is inspected when omitted")
    p.add_argument("--contract-values", help="JSON object of independently verified values for unmapped contract fields")
    return p


if __name__ == "__main__":
    arguments = parser().parse_args()
    try:
        sys.exit(run(arguments))
    except KeyboardInterrupt:
        sys.exit(130)
