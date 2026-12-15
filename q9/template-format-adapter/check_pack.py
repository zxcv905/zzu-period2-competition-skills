#!/usr/bin/env python3
"""Offline submission-resource preflight: text, size, frontmatter and examples."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ALLOWED = {".md", ".json", ".csv", ".txt", ".py", ".sh"}
MAX_FILES = 50
MAX_SINGLE = 500 * 1024
MAX_TOTAL = 2 * 1024 * 1024
SECRET_RE = re.compile(
    r"(?:-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----"
    r"|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"
    r"|\bgh[pousr]_[A-Za-z0-9]{30,}\b"
    r"|(?i:\b(?:api[_-]?key|access[_-]?token|secret[_-]?key)\s*[:=]\s*['\"][^'\"\r\n]{8,}))",
)


def main() -> None:
    errors = []
    files = []
    for base, directories, names in os.walk(ROOT):
        kept = []
        for name in directories:
            path = Path(base) / name
            if path.is_symlink():
                errors.append(f"symlink forbidden: {path.relative_to(ROOT)}")
            elif name in ("__pycache__", ".pytest_cache", ".mypy_cache"):
                errors.append(f"cache directory forbidden: {path.relative_to(ROOT)}")
            elif name != ".git":
                kept.append(name)
        directories[:] = kept
        for name in names:
            path = Path(base) / name
            files.append(path)
            if path.is_symlink():
                errors.append(f"symlink forbidden: {path.relative_to(ROOT)}")
                continue
            if path.suffix.lower() not in ALLOWED:
                errors.append(f"extension forbidden: {path.relative_to(ROOT)}")
                continue
            size = path.stat().st_size
            if size > MAX_SINGLE:
                errors.append(f"file exceeds 500KB: {path.relative_to(ROOT)}")
            data = path.read_bytes()
            if data.startswith(b"\xef\xbb\xbf") or b"\r" in data:
                errors.append(f"BOM/CR forbidden: {path.relative_to(ROOT)}")
            try:
                text = data.decode("utf-8")
                if SECRET_RE.search(text):
                    errors.append(f"high-risk credential pattern: {path.relative_to(ROOT)}")
            except UnicodeDecodeError:
                errors.append(f"not UTF-8: {path.relative_to(ROOT)}")
    if len(files) > MAX_FILES:
        errors.append(f"file count {len(files)} > {MAX_FILES}")
    total = sum(path.stat().st_size for path in files if path.is_file() and not path.is_symlink())
    if total > MAX_TOTAL:
        errors.append(f"total bytes {total} > {MAX_TOTAL}")
    skill = ROOT / "SKILL.md"
    if not skill.is_file():
        errors.append("top-level SKILL.md missing")
    else:
        text = skill.read_text(encoding="utf-8")
        if len(text.splitlines()) > 60:
            errors.append("SKILL.md exceeds 60 lines")
        match = re.match(r"\A---\n(.*?)\n---\n", text, re.S)
        if not match or not re.search(r"(?m)^name:\s*\S+", match.group(1) if match else "") or not re.search(r"(?m)^description:\s*\S+", match.group(1) if match else ""):
            errors.append("SKILL.md valid name/description frontmatter missing")
    profile_path = ROOT / "scripts" / "skill_profile.json"
    domain = "q6"
    if profile_path.is_file():
        domain = json.loads(profile_path.read_text(encoding="utf-8"))["domain"]
    submission = ROOT / "SUBMISSION.md"
    if domain in ("q6", "q7", "q9"):
        if not submission.is_file():
            errors.append("SUBMISSION.md required for Q6/Q7/Q9")
        else:
            text = submission.read_text(encoding="utf-8")
            for section in ("好任务", "好作品", "好效果"):
                if section not in text:
                    errors.append(f"SUBMISSION.md lacks {section}")
    elif submission.exists():
        errors.append("SUBMISSION.md not requested for Q8")
    for relative in ("scripts/run_case.py", "examples/case.json", "examples/task.md", "examples/deck_spec.json", "examples/synthetic_source.md", "references/spec.md"):
        if not (ROOT / relative).is_file():
            errors.append(f"required resource missing: {relative}")
    example = (ROOT / "examples" / "deck_spec.json").read_text(encoding="utf-8") if (ROOT / "examples" / "deck_spec.json").is_file() else ""
    if "synthetic" not in example.casefold():
        errors.append("example spec must be explicitly labelled synthetic")
    report = {"ok": not errors, "domain": domain, "file_count": len(files), "total_bytes": total,
              "largest_file_bytes": max((p.stat().st_size for p in files if p.is_file() and not p.is_symlink()), default=0), "errors": errors}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if not errors else 1)


if __name__ == "__main__":
    main()
