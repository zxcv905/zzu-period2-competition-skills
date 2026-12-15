#!/usr/bin/env python3
"""Deterministic, source-row-preserving chart construction.

Only bar, line and scatter plots are automated. Other chart types require an
explicit, source-checked specification rather than a guessed transformation.
"""
from __future__ import annotations

import colorsys
import csv
import hashlib
import html
import io
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class ChartError(ValueError):
    """A source or specification cannot support a defensible chart."""


@dataclass
class SourceTable:
    name: str
    path: str
    sha256: str
    fieldnames: list[str]
    rows: list[dict[str, str]]
    row_numbers: list[int] | None = None
    line_numbers: list[int | None] | None = None
    row_convention: str = "source_row is 1-based excluding the header; source_line is the physical 1-based starting line including the header"

    def source_record(self) -> dict[str, Any]:
        return {
            "table": self.name,
            "path": self.path,
            "sha256": self.sha256,
            "data_rows": len(self.rows),
            "columns": self.fieldnames,
            "row_convention": self.row_convention,
        }

    def source_location(self, index: int) -> tuple[int, int | None]:
        source_row = self.row_numbers[index] if self.row_numbers is not None else index + 1
        source_line = self.line_numbers[index] if self.line_numbers is not None else source_row + 1
        return source_row, source_line

    def row_for_source_row(self, source_row: int) -> dict[str, str]:
        if self.row_numbers is None:
            index = source_row - 1
        else:
            try:
                index = self.row_numbers.index(source_row)
            except ValueError as exc:
                raise ChartError(f"source row {source_row} is absent from the selected table") from exc
        if not 0 <= index < len(self.rows):
            raise ChartError(f"source row {source_row} is outside the selected table")
        return self.rows[index]


NUMBER_RE = re.compile(
    r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?%?$"
)
ERROR_WORDS = ("sem", "sd", "stderr", "std", "ci95", "ci_95", "error", "err", "误差", "标准差", "标准误")
N_WORDS = ("sample_size", "samplesize", "replicate", "replicates", "样本量", "重复数")
ID_WORDS = {"id", "index", "row", "order", "序号", "编号"}


def parse_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip().replace("−", "-").replace("–", "-")
    if not text:
        return None
    candidate = text
    if re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?%?", candidate):
        candidate = candidate.replace(",", "")
    if not NUMBER_RE.fullmatch(candidate):
        return None
    if candidate.endswith("%"):
        candidate = candidate[:-1]
    try:
        number = float(candidate)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def normalized(name: str) -> str:
    return re.sub(r"[\s\-]+", "_", name.strip().lower())


def is_95_ci(name: str) -> bool:
    key = normalized(name)
    compact = re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", key)
    return "95ci" in compact or "ci95" in compact or ("95" in key and ("confidence" in key or "置信" in key))


def ancillary_role(name: str) -> str | None:
    key = normalized(name)
    bare = re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", key)
    if bare in N_WORDS or key.startswith("n_") or key.endswith("_n") or bare == "n":
        return "n"
    if is_95_ci(name) or any(word in key for word in ERROR_WORDS):
        return "error"
    if any(token in key for token in ("signif", "pvalue", "p_value", "显著", "p值")):
        return "significance"
    return None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_delimited(path: Path, table_name: str | None = None) -> SourceTable:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ChartError(f"{path}: CSV/TSV must be UTF-8; transcode only after verifying the source encoding") from exc
    if not text.strip():
        raise ChartError(f"{path}: table is empty")
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    if path.suffix.lower() not in (".csv", ".tsv"):
        try:
            delimiter = csv.Sniffer().sniff(text[:8192], delimiters=",\t;").delimiter
        except csv.Error as exc:
            raise ChartError(f"{path}: cannot determine table delimiter") from exc
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    try:
        header = next(reader)
    except StopIteration as exc:
        raise ChartError(f"{path}: header row is missing") from exc
    fields = [str(item).strip() for item in header]
    if not fields or any(not item for item in fields) or len(set(fields)) != len(fields):
        raise ChartError(f"{path}: column names must be non-empty and unique")
    rows: list[dict[str, str]] = []
    line_numbers: list[int] = []
    previous_end = reader.line_num
    for values in reader:
        start_line = previous_end + 1
        previous_end = reader.line_num
        if not values:
            continue
        if len(values) > len(fields):
            raise ChartError(f"{path}: line {start_line} has more cells than the header")
        values += [""] * (len(fields) - len(values))
        cleaned = {field: value.strip() for field, value in zip(fields, values)}
        if any(cleaned.values()):
            rows.append(cleaned)
            line_numbers.append(start_line)
    if not rows:
        raise ChartError(f"{path}: no data rows")
    return SourceTable(
        name=table_name or path.stem,
        path=str(path),
        sha256=hashlib.sha256(raw).hexdigest(),
        fieldnames=fields,
        rows=rows,
        line_numbers=line_numbers,
        row_convention="source_row is the 1-based nonblank data-record index; source_line is the physical 1-based starting line including the header (multiline records span lines)",
    )


def numeric_columns(table: SourceTable, include_ancillary: bool = False) -> list[str]:
    result = []
    for column in table.fieldnames:
        if not include_ancillary and ancillary_role(column) is not None:
            continue
        values = [parse_number(row.get(column)) for row in table.rows]
        present = [value for value in values if value is not None]
        nonblank = sum(bool(row.get(column, "").strip()) for row in table.rows)
        if present and nonblank == len(present):
            result.append(column)
    return result


def infer_specification(table: SourceTable, task: str) -> dict[str, Any]:
    """Infer only an unambiguous specification; otherwise require explicit columns."""
    lower = task.lower()
    if re.search(r"scatter|散点", lower):
        chart_type = "scatter"
    elif re.search(r"line chart|折线", lower):
        chart_type = "line"
    elif re.search(r"heatmap|热图|boxplot|box plot|箱线", lower):
        raise ChartError("requested chart type needs an explicit source-checked graph specification; automatic inference is restricted to bar/line/scatter")
    else:
        chart_type = "bar"
    explicit_x = re.search(r"(?:x(?:-axis)?|横轴|x轴)\s*[:：=]\s*[\"'`]?([A-Za-z_][\w .()%/\-\u4e00-\u9fff]*)", task, re.I)
    explicit_y = re.search(r"(?:y(?:-axis)?|纵轴|y轴)\s*[:：=]\s*[\"'`]?([A-Za-z_][\w .()%/\-\u4e00-\u9fff]*)", task, re.I)
    x_column = next((c for c in table.fieldnames if explicit_x and c.lower() == explicit_x.group(1).strip().lower()), None)
    y_column = next((c for c in table.fieldnames if explicit_y and c.lower() == explicit_y.group(1).strip().lower()), None)
    numeric = numeric_columns(table)
    if x_column is None:
        if chart_type in ("line", "scatter") and len(numeric) >= 2:
            x_column = numeric[0]
        else:
            nonnumeric = [c for c in table.fieldnames if c not in numeric and normalized(c) not in ID_WORDS]
            if len(nonnumeric) == 1:
                x_column = nonnumeric[0]
            elif len(numeric) >= 1:
                candidates = [c for c in table.fieldnames if c not in numeric and ancillary_role(c) is None]
                if len(candidates) == 1:
                    x_column = candidates[0]
    if y_column is not None:
        y_columns = [y_column]
    elif chart_type in ("line", "scatter") and x_column in numeric:
        y_columns = [c for c in numeric if c != x_column]
    else:
        y_columns = numeric
    if not x_column or not y_columns:
        raise ChartError("cannot unambiguously identify x/y source columns; rerun with --x and --y after checking the table")
    if x_column in y_columns:
        raise ChartError("x and y columns must be different")
    if any(column not in table.fieldnames for column in [x_column, *y_columns]):
        raise ChartError("selected x/y column is absent from the selected source table")
    error_column = infer_error_column(table, task)
    return {"chart_type": chart_type, "x_column": x_column, "y_columns": y_columns, "series_column": None, "error_column": error_column}


def infer_error_column(table: SourceTable, task: str) -> str | None:
    """Resolve a task-requested error column without inferring its meaning."""
    error_requested = bool(re.search(r"error\s*bars?|errorbars?|误差棒|误差线|standard\s+(?:deviation|error)", task, re.I))
    if not error_requested:
        return None
    lower = task.lower()
    error_candidates = [column for column in table.fieldnames if ancillary_role(column) == "error"]
    mentioned = [column for column in error_candidates if column.lower() in lower]
    if len(mentioned) == 1:
        return mentioned[0]
    if len(error_candidates) == 1 and error_meaning(error_candidates[0]) in ("SD", "SEM", "95% CI"):
        return error_candidates[0]
    raise ChartError("the task requests error bars but no unique source-backed error column can be identified; pass --error-column after checking meaning and units")


def build_graph(
    table: SourceTable,
    chart_type: str,
    x_column: str,
    y_columns: list[str],
    series_column: str | None = None,
    error_column: str | None = None,
    title: str | None = None,
    x_label: str | None = None,
    y_label: str | None = None,
) -> dict[str, Any]:
    if chart_type not in ("bar", "line", "scatter"):
        raise ChartError(f"unsupported automatic chart type: {chart_type}; use an explicit graph specification")
    selected = [x_column, *y_columns]
    if series_column:
        selected.append(series_column)
    error_unit_status = None
    if error_column:
        selected.append(error_column)
        if len(y_columns) != 1:
            raise ChartError("one shared --error-column is only unambiguous with a single y column")
        y_unit, error_unit = unit_label(y_columns[0]), unit_label(error_column)
        if y_unit and error_unit and y_unit != error_unit:
            raise ChartError(f"y/error unit mismatch: {y_columns[0]} uses ({y_unit}) but {error_column} uses ({error_unit}); convert only under an explicit source-supported rule")
        error_unit_status = "match" if y_unit and error_unit else "needs_review"
    missing = [column for column in selected if column not in table.fieldnames]
    if missing:
        raise ChartError(f"columns absent from source table: {', '.join(missing)}")
    if series_column == x_column:
        raise ChartError("series and x columns must be different")
    definitions: list[tuple[str, str, str | None]] = []
    if series_column:
        if len(y_columns) != 1:
            raise ChartError("use either multiple y columns or --series, not both")
        group_values = list(dict.fromkeys(row[series_column] for row in table.rows))
        if any(not value for value in group_values):
            raise ChartError("blank series labels require source clarification")
        for value in group_values:
            definitions.append((value, y_columns[0], value))
    else:
        definitions = [(column, column, None) for column in y_columns]

    # A unit-bearing line x column with numeric entries must not silently turn
    # into a categorical axis merely because another x cell is nonnumeric.
    numeric_line_x = (
        chart_type == "line" and unit_label(x_column) is not None
        and any(parse_number(row.get(x_column)) is not None for row in table.rows)
    )
    series: list[dict[str, Any]] = []
    data_map: list[dict[str, Any]] = []
    omitted_rows: list[dict[str, Any]] = []
    for series_index, (series_name, y_column, group_value) in enumerate(definitions):
        points = []
        for row_index, row in enumerate(table.rows, start=1):
            if group_value is not None and row[series_column] != group_value:
                continue
            source_row, source_line = table.source_location(row_index - 1)
            x_raw, y_raw = row[x_column], row[y_column]
            y = parse_number(y_raw)
            x_numeric = parse_number(x_raw)
            invalid_column = None
            invalid_raw = None
            reason = None
            if y is None:
                invalid_column, invalid_raw, reason = y_column, y_raw, "missing or nonnumeric y"
            elif chart_type == "scatter" and x_numeric is None:
                invalid_column, invalid_raw, reason = x_column, x_raw, "missing or nonnumeric x required for scatter"
            elif chart_type == "line" and not x_raw.strip():
                invalid_column, invalid_raw, reason = x_column, x_raw, "missing x"
            elif numeric_line_x and x_numeric is None:
                invalid_column, invalid_raw, reason = x_column, x_raw, "nonnumeric x in numeric line source"
            if reason:
                omitted_rows.append({
                    "source_row": source_row, "source_line": source_line, "series": series_name,
                    "column": invalid_column, "raw_value": invalid_raw, "reason": reason,
                })
                continue
            error_raw = row.get(error_column, "") if error_column else ""
            error = parse_number(error_raw) if error_column else None
            if error_column and (error is None or error < 0):
                omitted_rows.append({
                    "source_row": source_row, "source_line": source_line, "series": series_name,
                    "column": error_column, "raw_value": error_raw,
                    "reason": "missing, nonnumeric or negative error value",
                })
                continue
            mark_id = f"mark-{chart_type}-{series_index}-{len(points)}"
            point = {
                "mark_id": mark_id,
                "x_raw": x_raw,
                "x": x_numeric,
                "y_raw": y_raw,
                "y": y,
                "error_raw": error_raw,
                "error": error,
                "source_row": source_row,
                "source_line": source_line,
            }
            points.append(point)
            mapping = {
                "mark": mark_id,
                "mark_type": chart_type,
                "series": series_name,
                "table": table.name,
                "source_path": table.path,
                "source_sha256": table.sha256,
                "source_row": source_row,
                "source_line": source_line,
                "x_column": x_column,
                "x_raw": x_raw,
                "y_column": y_column,
                "y_raw": y_raw,
                "x": x_numeric if chart_type in ("line", "scatter") else None,
                "y": y,
            }
            if error_column:
                mapping.update({"error_column": error_column, "error_raw": error_raw, "error": error})
            for column in table.fieldnames:
                if ancillary_role(column) in ("n", "significance"):
                    mapping[column] = row[column]
            data_map.append(mapping)
        if not points:
            raise ChartError(f"series {series_name!r} contains no plottable source rows")
        series.append({"name": series_name, "y_column": y_column, "group_value": group_value, "points": points})
    return {
        "chart_type": chart_type,
        "title": title or f"{', '.join(y_columns)} by {x_column}",
        "x_column": x_column,
        "y_columns": y_columns,
        "x_label": x_label or x_column,
        "y_label": y_label or (y_columns[0] if len(y_columns) == 1 else "Value"),
        "series_column": series_column,
        "error_column": error_column,
        "error_meaning": error_meaning(error_column) if error_column else None,
        "error_unit_status": error_unit_status,
        "series": series,
        "data_map": data_map,
        "omitted_rows": omitted_rows,
        "source": table.source_record(),
    }


def error_meaning(column: str | None) -> str | None:
    if not column:
        return None
    key = normalized(column)
    meanings = []
    if "sem" in key or "stderr" in key or "标准误" in key:
        meanings.append("SEM")
    if re.search(r"(^|_)sd($|_)", key) or "std" in key or "标准差" in key:
        meanings.append("SD")
    if is_95_ci(column):
        meanings.append("95% CI")
    return meanings[0] if len(meanings) == 1 else "unspecified error column; confirm meaning from source before submission"


def unit_label(column: str) -> str | None:
    """Return a normalized explicit parenthesized/bracketed unit, never infer one."""
    matches = re.findall(r"\(([^()]{1,30})\)|\[([^\[\]]{1,30})\]", column)
    if not matches:
        return None
    pair = matches[-1]
    value = (pair[0] or pair[1]).strip().lower().replace(" ", "")
    return value or None


def _nice_scale(vmin: float, vmax: float, include_zero: bool) -> tuple[float, float, list[float]]:
    if include_zero:
        vmin, vmax = min(0.0, vmin), max(0.0, vmax)
    if vmin == vmax:
        delta = max(1.0, abs(vmin) * 0.1)
        vmin, vmax = vmin - delta, vmax + delta
    span = vmax - vmin
    rough = span / 5.0
    power = 10 ** math.floor(math.log10(rough))
    fraction = rough / power
    step = power * (1 if fraction <= 1 else 2 if fraction <= 2 else 5 if fraction <= 5 else 10)
    low = math.floor(vmin / step) * step
    high = math.ceil(vmax / step) * step
    ticks = []
    value = low
    for _ in range(100):
        if value > high + step * 1e-8:
            break
        ticks.append(0.0 if abs(value) < step * 1e-10 else value)
        value += step
    return low, high, ticks


def _fmt_tick(value: float) -> str:
    if value == 0:
        return "0"
    magnitude = abs(value)
    if magnitude >= 1e6 or magnitude < 1e-3:
        return f"{value:.2e}"
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return text


def _text_width(text: str, font_size: float) -> float:
    return sum(font_size if ord(char) > 255 else font_size * 0.56 for char in str(text))


def _series_color(index: int) -> str:
    palette = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#666666"]
    if index < len(palette):
        return palette[index]
    hue = (index * 137.508) % 360
    red, green, blue = colorsys.hls_to_rgb(hue / 360, 0.42, 0.62)
    return f"#{round(red*255):02x}{round(green*255):02x}{round(blue*255):02x}"


def render_svg(graph: dict[str, Any], font_family: str, output_size: tuple[int, int] | None = None) -> tuple[str, dict[str, Any]]:
    points_all = [point for series in graph["series"] for point in series["points"]]
    categories = list(dict.fromkeys(point["x_raw"] for point in points_all))
    chart_type = graph["chart_type"]
    numeric_x = chart_type in ("line", "scatter") and all(point["x"] is not None for point in points_all)
    category_count = max(1, len(categories))
    series_count = len(graph["series"])
    replicate_slots = []
    if chart_type == "bar":
        for series in graph["series"]:
            counts = {category: sum(point["x_raw"] == category for point in series["points"]) for category in categories}
            replicate_slots.append(max(1, max(counts.values(), default=1)))
    total_slots = sum(replicate_slots) if chart_type == "bar" else series_count
    width = max(1200, min(2400, 180 + category_count * max(70, total_slots * 34)))
    longest_legend = max((_text_width(series["name"], 15) + 45 for series in graph["series"]), default=140)
    width = max(width, min(2400, 200 + int(longest_legend)))
    height = 800
    left, right, bottom = 145, 55, 165
    plot_w = width - left - right
    legend_items = [(index, str(series["name"]), max(140, _text_width(series["name"], 15) + 45)) for index, series in enumerate(graph["series"])]
    legend_overflow = any(item_width > plot_w for _, _, item_width in legend_items)
    legend_rows: list[list[tuple[int, str, float, float]]] = []
    current_row: list[tuple[int, str, float, float]] = []
    used_width = 0.0
    for index, label, item_width in legend_items:
        if current_row and used_width + item_width > plot_w:
            legend_rows.append(current_row)
            current_row, used_width = [], 0.0
        current_row.append((index, label, used_width, item_width))
        used_width += item_width
    if current_row:
        legend_rows.append(current_row)
    top = max(145, 110 + 30 * max(1, len(legend_rows)))
    plot_h = height - top - bottom
    if plot_w < 200 or plot_h < 180:
        raise ChartError("logical canvas is too small for the requested series and axes; use a larger canvas or a specialized layout")
    output_width, output_height = output_size or (width, height)
    if not isinstance(output_width, int) or not isinstance(output_height, int) or output_width <= 0 or output_height <= 0:
        raise ChartError("requested output canvas dimensions must be positive integers")
    y_values = []
    for point in points_all:
        y_values.append(point["y"])
        if point["error"] is not None:
            y_values.extend([point["y"] - point["error"], point["y"] + point["error"]])
    ymin, ymax, yticks = _nice_scale(min(y_values), max(y_values), include_zero=chart_type == "bar")
    if numeric_x:
        xmin, xmax, xticks = _nice_scale(min(point["x"] for point in points_all), max(point["x"] for point in points_all), include_zero=False)
    else:
        xmin, xmax, xticks = 0.0, 1.0, []
    bar_extents: list[tuple[str, float, float]] = []

    def sy(value: float) -> float:
        return top + (ymax - value) / (ymax - ymin) * plot_h

    def sx_numeric(value: float) -> float:
        return left + (value - xmin) / (xmax - xmin) * plot_w

    def category_center(index: int) -> float:
        return left + (index + 0.5) / category_count * plot_w

    def esc(value: Any) -> str:
        return html.escape(str(value), quote=True)

    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{output_width}" height="{output_height}" viewBox="0 0 {width} {height}" data-logical-width="{width}" data-logical-height="{height}" role="img" aria-labelledby="chart-title chart-desc">',
        f'<title id="chart-title">{esc(graph["title"])}</title>',
        f'<desc id="chart-desc">Editable {chart_type} chart generated directly from {esc(graph["source"]["table"])}; each data mark has a source-row identifier.</desc>',
        f'<g id="layer-background"><rect id="canvas" x="0" y="0" width="{width}" height="{height}" fill="#ffffff"/></g>',
        f'<g id="layer-title" font-family="{esc(font_family)}" fill="#1a1a1a">',
        f'<text id="title" x="{width/2:.2f}" y="42" text-anchor="middle" font-size="25" font-weight="600">{esc(graph["title"])}</text>',
        '</g>',
    ]
    out.append(f'<g id="layer-legend" font-family="{esc(font_family)}" font-size="15">')
    for row_index, row in enumerate(legend_rows):
        legend_y = 69 + row_index * 24
        for index, label, offset, item_width in row:
            legend_x = left + offset
            out.append(f'<g id="legend-series-{index}"><rect x="{legend_x:.2f}" y="{legend_y}" width="22" height="12" fill="{_series_color(index)}"/><text x="{legend_x + 30:.2f}" y="{legend_y + 11}">{esc(label)}</text></g>')
    out.append('</g>')
    out.append(f'<g id="layer-grid" stroke="#d9dee3" stroke-width="1">')
    for tick in yticks:
        y = sy(tick)
        out.append(f'<line id="grid-y-{esc(_fmt_tick(tick))}" x1="{left}" y1="{y:.2f}" x2="{width-right}" y2="{y:.2f}"/>')
    out.append('</g>')
    out.append(f'<g id="layer-axes" font-family="{esc(font_family)}" stroke="#333333" fill="#333333">')
    out.append(f'<line id="axis-y" x1="{left}" y1="{top}" x2="{left}" y2="{top+plot_h}" stroke-width="1.5"/>')
    out.append(f'<line id="axis-x" x1="{left}" y1="{sy(0) if ymin <= 0 <= ymax else top+plot_h:.2f}" x2="{width-right}" y2="{sy(0) if ymin <= 0 <= ymax else top+plot_h:.2f}" stroke-width="1.5"/>')
    out.append('<g id="y-tick-labels" stroke="none" font-size="14">')
    for tick in yticks:
        out.append(f'<text id="ytick-{esc(_fmt_tick(tick))}" x="{left-12}" y="{sy(tick)+5:.2f}" text-anchor="end">{esc(_fmt_tick(tick))}</text>')
    out.append('</g>')
    if numeric_x:
        out.append('<g id="x-ticks" font-size="14">')
        for tick in xticks:
            x = sx_numeric(tick)
            out.append(f'<line x1="{x:.2f}" y1="{top+plot_h}" x2="{x:.2f}" y2="{top+plot_h+7}"/><text x="{x:.2f}" y="{top+plot_h+27}" text-anchor="middle" stroke="none">{esc(_fmt_tick(tick))}</text>')
        out.append('</g>')
    else:
        rotate = category_count > 8 or max((_text_width(c, 14) for c in categories), default=0) > plot_w / category_count - 6
        out.append(f'<g id="x-category-labels" font-size="14" stroke="none" data-rotated="{str(rotate).lower()}">')
        for index, category in enumerate(categories):
            x = category_center(index)
            if rotate:
                out.append(f'<text id="xcat-{index}" x="{x:.2f}" y="{top+plot_h+24}" text-anchor="end" transform="rotate(-32 {x:.2f} {top+plot_h+24})">{esc(category)}</text>')
            else:
                out.append(f'<text id="xcat-{index}" x="{x:.2f}" y="{top+plot_h+27}" text-anchor="middle">{esc(category)}</text>')
        out.append('</g>')
    out.append(f'<text id="x-axis-label" x="{left+plot_w/2:.2f}" y="{height-28}" text-anchor="middle" stroke="none" font-size="18">{esc(graph["x_label"])}</text>')
    out.append(f'<text id="y-axis-label" x="35" y="{top+plot_h/2:.2f}" text-anchor="middle" stroke="none" font-size="18" transform="rotate(-90 35 {top+plot_h/2:.2f})">{esc(graph["y_label"])}</text>')
    out.append('</g>')
    out.append(f'<g id="layer-data" font-family="{esc(font_family)}">')
    for series_index, series in enumerate(graph["series"]):
        color = _series_color(series_index)
        out.append(f'<g id="series-{series_index}" data-series="{esc(series["name"])}" data-y-column="{esc(series["y_column"])}">')
        points = series["points"]
        positions: dict[str, tuple[float, float]] = {}
        if chart_type == "bar":
            group_step = plot_w / category_count
            group_width = group_step * 0.74
            bar_width = group_width / total_slots
            preceding_slots = sum(replicate_slots[:series_index])
            seen_in_category: dict[str, int] = {}
            for point in points:
                cat_index = categories.index(point["x_raw"])
                replicate_index = seen_in_category.get(point["x_raw"], 0)
                seen_in_category[point["x_raw"]] = replicate_index + 1
                point["replicate_index"] = replicate_index
                slot_index = preceding_slots + replicate_index
                x = left + cat_index * group_step + group_step * 0.13 + slot_index * bar_width
                y_value, y_zero = sy(point["y"]), sy(0)
                rect_y, rect_h = min(y_value, y_zero), abs(y_zero - y_value)
                positions[point["mark_id"]] = (x + bar_width / 2, y_value)
                bar_extents.append((point["mark_id"], x, x + max(1.0, bar_width - 2)))
                out.append(f'<rect id="{point["mark_id"]}" data-source-row="{point["source_row"]}" data-replicate-index="{replicate_index}" data-value="{esc(point["y_raw"])}" x="{x:.2f}" y="{rect_y:.2f}" width="{max(1.0, bar_width-2):.2f}" height="{(0.5 if rect_h == 0 else rect_h):.2f}" fill="{color}" fill-opacity="0.88"/>')
        else:
            for point in points:
                index = categories.index(point["x_raw"])
                x = sx_numeric(point["x"]) if numeric_x else category_center(index)
                positions[point["mark_id"]] = (x, sy(point["y"]))
            if chart_type == "line":
                path = " ".join(("M" if i == 0 else "L") + f" {positions[p['mark_id']][0]:.2f} {positions[p['mark_id']][1]:.2f}" for i, p in enumerate(points))
                out.append(f'<path id="line-series-{series_index}" d="{path}" fill="none" stroke="{color}" stroke-width="2.5"/>')
            for point in points:
                x, y = positions[point["mark_id"]]
                out.append(f'<circle id="{point["mark_id"]}" data-source-row="{point["source_row"]}" data-value="{esc(point["y_raw"])}" cx="{x:.2f}" cy="{y:.2f}" r="5" fill="{color}" stroke="#ffffff" stroke-width="1"/>')
        for point in points:
            if point["error"] is None:
                continue
            x, _ = positions[point["mark_id"]]
            top_y, bottom_y = sy(point["y"] + point["error"]), sy(point["y"] - point["error"])
            out.append(f'<g id="error-{point["mark_id"]}" stroke="{color}" stroke-width="1.4"><line x1="{x:.2f}" y1="{top_y:.2f}" x2="{x:.2f}" y2="{bottom_y:.2f}"/><line x1="{x-5:.2f}" y1="{top_y:.2f}" x2="{x+5:.2f}" y2="{top_y:.2f}"/><line x1="{x-5:.2f}" y1="{bottom_y:.2f}" x2="{x+5:.2f}" y2="{bottom_y:.2f}"/></g>')
        if chart_type == "bar" and len(points_all) <= 32:
            out.append('<g class="data-values" font-size="12" fill="#222222">')
            for point in points:
                x, y = positions[point["mark_id"]]
                extent = point["error"] or 0.0
                anchor_y = sy(point["y"] + extent) - 8 if point["y"] >= 0 else sy(point["y"] - extent) + 16
                out.append(f'<text id="label-{point["mark_id"]}" x="{x:.2f}" y="{anchor_y:.2f}" text-anchor="middle">{esc(point["y_raw"])}</text>')
            out.append('</g>')
        out.append('</g>')
    out.append('</g>')
    if graph["error_column"]:
        out.append(f'<g id="layer-error-note" font-family="{esc(font_family)}"><text id="error-meaning" x="{width-right}" y="{top-33}" text-anchor="end" font-size="13" fill="#444444">Error bars: {esc(graph["error_meaning"])}</text></g>')
    out.append(f'<g id="layer-source" font-family="{esc(font_family)}"><text id="source-note" x="{left}" y="{height-7}" font-size="11" fill="#555555">Source: {esc(graph["source"]["table"])}; row-level mapping in data_map.json</text></g>')
    out.append('</svg>')
    bars_overlap = any(
        first[0] != second[0] and min(first[2], second[2]) - max(first[1], second[1]) > 0.01
        for index, first in enumerate(bar_extents) for second in bar_extents[index + 1:]
    )
    title_overflow = _text_width(graph["title"], 25) > width - 80
    layout = {
        "canvas": {"width": width, "height": height},
        "output_canvas": {"width": output_width, "height": output_height, "custom": output_size is not None},
        "plot_bounds": {"left": left, "right": width-right, "top": top, "bottom": top+plot_h},
        "categories": category_count,
        "series": series_count,
        "data_marks": len(points_all),
        "legend_entries": series_count,
        "legend_rows": len(legend_rows),
        "numeric_x": numeric_x,
        "y_domain": [ymin, ymax],
        "x_domain": [xmin, xmax] if numeric_x else None,
        "bar_slots": replicate_slots,
        "checks": [
            {"check": "one SVG element id per data mark", "result": "pass" if len({p['mark_id'] for p in points_all}) == len(points_all) else "fail"},
            {"check": "axis labels present", "result": "pass" if graph["x_label"] and graph["y_label"] else "fail"},
            {"check": "finite y domain", "result": "pass" if math.isfinite(ymin) and math.isfinite(ymax) and ymax > ymin else "fail"},
            {"check": "all series appear in legend", "result": "needs_review" if legend_overflow else "pass", "rendered_entries": series_count, "rows": len(legend_rows)},
            {"check": "bar marks do not overlap", "result": "fail" if bars_overlap else "pass" if chart_type == "bar" else "not_applicable", "bar_count": len(bar_extents)},
            {"check": "title fits logical canvas", "result": "needs_review" if title_overflow else "pass"},
            {"check": "requested output canvas is valid", "result": "pass", "width": output_width, "height": output_height},
        ],
    }
    return "\n".join(out) + "\n", layout
