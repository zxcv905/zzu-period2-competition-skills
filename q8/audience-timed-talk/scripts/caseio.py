#!/usr/bin/env python3
"""Case/spec I/O and conservative, type-preserving result contracts.

Only Python's standard library is required.  This module never infers scientific
content: all claims, quotations and uncertainty come from deck_spec.json.
"""
from __future__ import annotations

import copy
import json
import os
import re
import time
from pathlib import Path
from typing import Any

FIXED_KEYS = (
    "case_id", "parse", "case_status", "artifact", "sources", "evidence",
    "verification", "change_log", "missing_information", "uncertainty",
)
STATUS_VALUES = {"complete", "incomplete", "blocked", "failed"}


class BudgetExceeded(RuntimeError):
    """A safe stopping point reached the per-case wall-clock budget."""


def check_deadline(deadline: float | None, stage: str) -> None:
    if deadline is not None and time.monotonic() >= deadline:
        raise BudgetExceeded(f"runtime budget exhausted before {stage}")


def subprocess_timeout(deadline: float | None, maximum: float) -> float:
    """Bound a child process by both its normal timeout and the case budget."""
    if deadline is None:
        return maximum
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise BudgetExceeded("runtime budget exhausted before starting subprocess")
    return max(0.05, min(maximum, remaining))


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=False)
        handle.write("\n")
    os.replace(temporary, path)


def case_identifier(case: Any, case_path: Path | None = None) -> str:
    if isinstance(case, dict):
        for key in ("case_id", "caseId", "id"):
            value = case.get(key)
            if isinstance(value, (str, int)) and str(value):
                return str(value)
    return case_path.stem if case_path else "unknown_case"


def output_contract(case: Any) -> dict[str, Any]:
    """Return the contract as a key -> exemplar/schema mapping.

    Organizer cases have used both exemplar objects and JSON-Schema-like
    objects.  Unknown fields are retained and their original types are checked
    before the final write.  No field name is guessed when a contract is absent.
    """
    if not isinstance(case, dict):
        return {}
    raw = case.get("output_contract", case.get("outputContract", {}))
    if isinstance(raw, dict):
        if isinstance(raw.get("properties"), dict):
            return copy.deepcopy(raw["properties"])
        for wrapper in ("fields", "outputs", "result"):
            if isinstance(raw.get(wrapper), dict):
                inner = raw[wrapper]
                if isinstance(inner.get("properties"), dict):
                    return copy.deepcopy(inner["properties"])
                return copy.deepcopy(inner)
        return copy.deepcopy(raw)
    if isinstance(raw, list):
        fields = {}
        for item in raw:
            if isinstance(item, str):
                fields[item] = ""
            elif isinstance(item, dict) and isinstance(item.get("name", item.get("key")), str):
                name = item.get("name", item.get("key"))
                fields[name] = copy.deepcopy(item.get("schema", item))
        return fields
    return {}


def schema_type(exemplar: Any) -> str:
    if isinstance(exemplar, str) and exemplar in ("array", "object", "string", "number", "integer", "boolean"):
        return exemplar
    if isinstance(exemplar, dict):
        declared = exemplar.get("type")
        if isinstance(declared, list):
            declared = next((item for item in declared if item != "null"), None)
        if declared is None:
            for combinator in ("anyOf", "oneOf"):
                choices = exemplar.get(combinator)
                if isinstance(choices, list) and choices:
                    declared = schema_type(choices[0])
                    break
        if declared == "array" or "items" in exemplar:
            return "array"
        if declared == "object" or "properties" in exemplar:
            return "object"
        if declared in ("string", "number", "integer", "boolean"):
            return declared
        if isinstance(exemplar.get("enum"), list):
            choices = [item for item in exemplar["enum"] if item is not None]
            if choices:
                return schema_type(choices[0])
        return "object"
    if isinstance(exemplar, list):
        return "array"
    if isinstance(exemplar, bool):
        return "boolean"
    if isinstance(exemplar, int):
        return "integer"
    if isinstance(exemplar, float):
        return "number"
    if exemplar is None:
        return "unknown"
    return "string"


def placeholder_for_type(kind: str) -> Any:
    return {
        "array": [], "object": {}, "boolean": False,
        "integer": 0, "number": 0.0, "unknown": "missing",
    }.get(kind, "missing")


def _base_result(case_id: str) -> dict[str, Any]:
    return {
        "case_id": case_id,
        "parse": {"status": "failed", "notes": ["run has not completed"]},
        "case_status": "failed",
        "artifact": {"editable_source": "", "exports": [], "preview": ""},
        "sources": [],
        "evidence": [],
        "verification": [],
        "change_log": [],
        "missing_information": [],
        "uncertainty": [],
    }


def _known_key_value(key: str, base: dict[str, Any]) -> tuple[bool, Any]:
    # Only engine-owned fixed keys take precedence. Additional keys may already
    # contain neutral placeholders from initial_result and must still accept
    # explicit, type-checked result_fields during finalization.
    if key in FIXED_KEYS and key in base:
        return True, copy.deepcopy(base[key])
    aliases = {
        "status": "case_status", "parse_status": "parse",
        "artifacts": "artifact", "source": "sources",
        "source_evidence": "evidence", "checks": "verification",
        "changes": "change_log", "missing": "missing_information",
        "limitations": "uncertainty", "id": "case_id",
    }
    if key in aliases:
        return True, copy.deepcopy(base[aliases[key]])
    return False, None


def mirror_contract(contract: dict[str, Any], base: dict[str, Any],
                    supplied: dict[str, Any] | None = None) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Mirror root keys and use only explicit Agent-supplied additional values.

    Engine-owned status/artifact/evidence keys cannot be overridden by supplied
    values. Additional values must be present and match the declared type.
    """
    result = copy.deepcopy(base)
    supplied = supplied if isinstance(supplied, dict) else {}
    missing: list[dict[str, str]] = []
    for key, exemplar in contract.items():
        known, value = _known_key_value(key, base)
        kind = schema_type(exemplar)
        if known:
            if kind == "unknown" or value is None or schema_matches(value, kind):
                result[key] = value
                continue
            # Known aliases occasionally use a scalar instead of an object.  A
            # compact JSON value would violate the requested type, so preserve
            # the type and record the inability to map its exact semantics.
            result[key] = placeholder_for_type(kind)
            missing.append({"field": key, "reason": f"engine value does not match contract type {kind}"})
            continue
        if key in supplied:
            value = supplied[key]
            empty_string = isinstance(value, str) and not value.strip()
            if not empty_string and value is not None and (kind == "unknown" or schema_matches(value, kind)):
                result[key] = copy.deepcopy(value)
            else:
                result[key] = placeholder_for_type(kind)
                missing.append({"field": key, "reason": f"Agent-supplied result_fields value is empty or does not match contract type {kind}"})
            continue
        result[key] = placeholder_for_type(kind)
        missing.append({
            "field": key,
            "reason": "no safe domain-specific mapping for this additional contract key; supply a source-grounded result_fields value of the declared type",
        })
    return result, missing


def schema_matches(value: Any, kind: str) -> bool:
    if kind == "array":
        return isinstance(value, list)
    if kind == "object":
        return isinstance(value, dict)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "string":
        return isinstance(value, str)
    return True


def contract_type_errors(contract: dict[str, Any], result: dict[str, Any]) -> list[str]:
    errors = []
    for key, exemplar in contract.items():
        if key not in result:
            errors.append(f"missing root key: {key}")
            continue
        kind = schema_type(exemplar)
        if kind != "unknown" and not schema_matches(result[key], kind):
            errors.append(f"{key}: expected {kind}, got {type(result[key]).__name__}")
    return errors


def initial_result(case: Any, case_path: Path, out_dir: Path, reason: str = "run initialized") -> dict[str, Any]:
    cid = case_identifier(case, case_path)
    base = _base_result(cid)
    base["parse"] = {"status": "partial", "notes": [reason]}
    base["case_status"] = "incomplete"
    contract = output_contract(case)
    result, unmapped = mirror_contract(contract, base)
    result["missing_information"].extend(unmapped)
    write_json(out_dir / "result.json", result)
    return result


def finalize_result(case: Any, case_path: Path, out_dir: Path, base: dict[str, Any],
                    contract_values: dict[str, Any] | None = None) -> dict[str, Any]:
    contract = output_contract(case)
    mirrored, unmapped = mirror_contract(contract, base, contract_values)
    existing = mirrored.setdefault("missing_information", [])
    if isinstance(existing, list):
        known = {(x.get("field"), x.get("reason")) for x in existing if isinstance(x, dict)}
        for item in unmapped:
            marker = (item["field"], item["reason"])
            if marker not in known:
                existing.append(item)
    if unmapped and mirrored.get("case_status") == "complete":
        mirrored["case_status"] = "incomplete"
    errors = contract_type_errors(contract, mirrored)
    if errors:
        # This is an explicit validation failure, not a license to emit null.
        mirrored.setdefault("verification", []).append({
            "check": "output_contract root keys and types", "result": "fail",
            "detail": "; ".join(errors),
        })
        mirrored["case_status"] = "failed"
    mirrored.setdefault("case_id", case_identifier(case, case_path))
    for key in FIXED_KEYS:
        mirrored.setdefault(key, copy.deepcopy(_base_result(mirrored["case_id"])[key]))
    write_json(out_dir / "result.json", mirrored)
    return mirrored


def resolve_input_path(value: str | os.PathLike[str], spec_path: Path | None, case_path: Path | None) -> Path:
    """Resolve only real local files; never resolve package-development paths."""
    candidate = Path(value).expanduser()
    attempts = []
    if candidate.is_absolute():
        attempts.append(candidate)
    else:
        if spec_path:
            attempts.append(spec_path.parent / candidate)
        if case_path:
            attempts.append(case_path.parent / candidate)
            attempts.append(case_path.parent / "materials" / candidate)
        attempts.append(Path("/input") / candidate)
        attempts.append(Path.cwd() / candidate)
    for attempt in attempts:
        try:
            if attempt.is_file():
                return attempt.resolve()
        except OSError:
            continue
    # Return the most useful deterministic path for diagnostics.
    return attempts[0] if attempts else candidate


def source_records(spec: dict[str, Any], spec_path: Path, case_path: Path) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    raw = spec.get("sources", [])
    if isinstance(raw, dict):
        raw = [dict(value, id=key) if isinstance(value, dict) else {"id": key, "path": value}
               for key, value in raw.items()]
    if not isinstance(raw, list):
        return records
    for index, item in enumerate(raw):
        if isinstance(item, str):
            item = {"path": item}
        if not isinstance(item, dict) or not item.get("path"):
            continue
        path = resolve_input_path(str(item["path"]), spec_path, case_path)
        key = str(item.get("id") or item.get("name") or item["path"])
        records[key] = dict(item, id=key, resolved_path=str(path))
        records[str(item["path"])] = records[key]
        records[path.name] = records[key]
    return records


def parse_task_constraints(task_text: str) -> dict[str, Any]:
    """Parse explicit audience/time/count/minimum-font constraints only.

    We intentionally do not infer a count from bullets or arbitrary numbers.
    deck_spec.json can repeat the constraints; disagreement is a hard failure.
    """
    found: dict[str, Any] = {}
    audience_patterns = (
        r"(?im)^\s*(?:audience|target audience|听众|目标听众)\s*[:：=]\s*([^\n;；]+)",
        r"(?:audience|听众)(?:\s+is|\s+are|为|是)\s*([^\n.;；]+)",
    )
    for pattern in audience_patterns:
        match = re.search(pattern, task_text, re.I)
        if match:
            found["audience"] = match.group(1).strip()
            break
    duration_patterns = (
        r"(?i)(?:talk(?:\s+duration)?|presentation(?:\s+duration)?|duration|time limit|汇报时长|演讲时长|报告时长|时长)\D{0,16}(\d+(?:\.\d+)?)\s*(minutes?|mins?|分钟|seconds?|secs?|秒)",
        r"(?i)(\d+(?:\.\d+)?)\s*(minutes?|mins?|分钟|seconds?|secs?|秒)\s*(?:talk|presentation|汇报|演讲|报告)",
    )
    for pattern in duration_patterns:
        match = re.search(pattern, task_text)
        if match:
            number, unit = float(match.group(1)), match.group(2).lower()
            seconds = number * 60 if unit.startswith(("min", "分钟")) else number
            found["talk_seconds"] = int(round(seconds))
            break
    tolerance_patterns = (
        r"(?i)(?:timing\s+tolerance|time\s+tolerance|duration\s+tolerance|tolerance|时长容差|时间容差|容差)\D{0,12}(\d+(?:\.\d+)?)\s*(minutes?|mins?|分钟|seconds?|secs?|秒)",
        r"(?i)(?:±|\+/-)\s*(\d+(?:\.\d+)?)\s*(minutes?|mins?|分钟|seconds?|secs?|秒)",
    )
    for pattern in tolerance_patterns:
        match = re.search(pattern, task_text)
        if match:
            number, unit = float(match.group(1)), match.group(2).lower()
            seconds = number * 60 if unit.startswith(("min", "分钟")) else number
            found["timing_tolerance_seconds"] = int(round(seconds))
            break
    count_patterns = (
        r"(?i)(?:slide_count|slide count|main slide count|total slide count|幻灯片页数|总页数|页数)\D{0,12}(\d+)\s*(?:slides?|页)?",
        r"(?i)(\d+)\s*(?:slides?|页)(?:\s+(?:total|main))?\s*(?:limit|maximum|max|上限|总)?",
    )
    for pattern in count_patterns:
        match = re.search(pattern, task_text)
        if match:
            found["slide_count"] = int(match.group(1))
            break
    if re.search(r"(?i)(?:main slides?|正文页|主讲页)\D{0,6}\d+", task_text):
        found["slide_count_scope"] = "main"
    elif re.search(r"(?i)(?:total slides?|总页数|全部页)", task_text):
        found["slide_count_scope"] = "total"
    font_patterns = (
        r"(?i)(?:minimum|min)(?:\s+body)?\s+font(?:\s+size)?\D{0,8}(\d+(?:\.\d+)?)\s*pt",
        r"(?:最小字号|字号不低于|字号不小于)\D{0,5}(\d+(?:\.\d+)?)\s*(?:pt|磅)?",
    )
    for pattern in font_patterns:
        match = re.search(pattern, task_text)
        if match:
            found["min_font_pt"] = float(match.group(1))
            break
    return found


def merged_constraints(spec: dict[str, Any], task_text: str) -> tuple[dict[str, Any], list[str]]:
    raw = spec.get("constraints", {})
    if not isinstance(raw, dict):
        raw = {}
    result = dict(raw)
    for key in ("audience", "talk_seconds", "slide_count", "slide_count_scope", "min_font_pt", "timing_tolerance_seconds"):
        if key not in result and key in spec:
            result[key] = spec[key]
    task = parse_task_constraints(task_text)
    errors = []
    for key, value in task.items():
        if key in result:
            left = str(result[key]).strip().casefold() if key == "audience" else result[key]
            right = str(value).strip().casefold() if key == "audience" else value
            if key in ("talk_seconds", "slide_count", "timing_tolerance_seconds") and left != right:
                try:
                    equal = float(left) == float(right)
                except (TypeError, ValueError):
                    equal = False
                if not equal:
                    errors.append(f"{key} differs between task ({value}) and spec ({result[key]})")
            elif left != right:
                errors.append(f"{key} differs between task ({value!r}) and spec ({result[key]!r})")
        else:
            result[key] = value
    result.setdefault("slide_count_scope", "total")
    result.setdefault("min_font_pt", 12.0)
    result["task_values"] = task
    return result, errors
