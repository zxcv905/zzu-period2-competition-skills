#!/usr/bin/env python3
"""Reopen and verify one generated chart without changing its result.json."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from run_case import embedded_table, read_delimited, read_excel_table, read_json_table
from verify import result_check, verify_source_cells, verify_svg, verify_source_versions


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def reload_source_table(graph):
    source = graph["source"]
    path = Path(source["path"])
    suffix = path.suffix.lower()
    if source["table"].startswith("case.json:"):
        case = json.loads(path.read_text(encoding="utf-8-sig"))
        table = embedded_table(path, case)
        if table is None:
            raise ValueError("embedded source table is no longer unambiguous")
        return table
    if suffix in (".csv", ".tsv"):
        return read_delimited(path, table_name=source["table"])
    if suffix == ".json":
        return read_json_table(path)
    if suffix in (".xlsx", ".xlsm"):
        sheet = source["table"].split(":", 1)[-1]
        return read_excel_table(path, sheet)
    raise ValueError(f"unsupported source for independent reread: {path}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="existing single-case output directory")
    args = parser.parse_args()
    out = args.out.resolve()
    report_path = out / "svg_verification.json"
    try:
        graph = json.loads((out / "graph.json").read_text(encoding="utf-8"))
        data_map = json.loads((out / "data_map.json").read_text(encoding="utf-8"))
        layout = json.loads((out / "layout_check.json").read_text(encoding="utf-8"))
        map_problems = [] if data_map == graph.get("data_map") else ["data_map.json differs from graph.json data_map"]
        checks = [result_check("data map matches graph", map_problems, mapped_marks=len(data_map))]
        checks.append(verify_source_versions(graph))
        try:
            table = reload_source_table(graph)
            checks.append(verify_source_cells(graph, table))
        except Exception as exc:
            checks.append(result_check("source cells match data map", [f"independent source reread: {type(exc).__name__}: {exc}"]))
        checks.extend(verify_svg(graph, None, out / "figure.svg", layout))
    except Exception as exc:
        checks = [{"check": "verification inputs readable", "result": "fail", "problems": [f"{type(exc).__name__}: {exc}"]}]
    failed = [item for item in checks if item.get("result") != "pass"]
    report = {"status": "fail" if failed else "pass", "checks": checks, "failed_checks": len(failed)}
    write_json(report_path, report)
    print(json.dumps({"status": report["status"], "failed_checks": len(failed), "report": str(report_path)}, ensure_ascii=False))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
