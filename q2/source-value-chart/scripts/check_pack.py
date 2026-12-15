#!/usr/bin/env python3
"""Validate the contest Skill directory; optionally build a deterministic ZIP."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import stat
import sys
import zipfile
from pathlib import Path

ALLOWED = {".md", ".json", ".csv", ".txt", ".py", ".sh"}
MAX_FILES, MAX_FILE, MAX_TOTAL = 50, 500 * 1024, 2 * 1024 * 1024
SECRET_PATTERNS = [
    re.compile(r"asp_[A-Za-z0-9]{16,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{16,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{16,}"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"(?:PLAYGROUND_TOKEN|GITHUB_TOKEN|BOHRIUM_API_KEY)\s*=\s*[^\s<][^\s]*"),
]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate(root: Path, require_github: bool) -> tuple[list[str], list[dict[str, object]]]:
    problems: list[str] = []
    manifest: list[dict[str, object]] = []
    if not root.is_dir():
        return [f"not a directory: {root}"], manifest
    skill = root / "SKILL.md"
    if not skill.is_file():
        problems.append("SKILL.md is missing at package root")
    else:
        text = skill.read_text(encoding="utf-8")
        match = re.match(r"\A---\n(.*?)\n---\n", text, re.S)
        if not match:
            problems.append("SKILL.md has no LF-delimited YAML frontmatter")
        else:
            fields = re.findall(r"^([A-Za-z_-]+):", match.group(1), re.M)
            if set(fields) != {"name", "description"} or len(fields) != 2:
                problems.append(f"frontmatter must contain only name and description; found {fields}")
            name = re.search(r"^name:\s*([^\n]+)$", match.group(1), re.M)
            if not name or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name.group(1).strip()):
                problems.append("frontmatter name must be a non-empty lowercase slug")
            description = re.search(r"^description:\s*([^\n]+)$", match.group(1), re.M)
            if not description or not description.group(1).strip():
                problems.append("frontmatter description must be non-empty")
            # Staging/install roots (skill/, weekly-skill/) need not rename the
            # stable Skill identifier; only the declared slug is validated.
    files = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink():
            problems.append(f"symlink: {rel}")
        elif path.is_file():
            files.append((path, rel))
        elif path.is_dir():
            continue
        else:
            problems.append(f"unsupported filesystem entry: {rel}")
    if len(files) > MAX_FILES:
        problems.append(f"{len(files)} files exceeds {MAX_FILES}")
    total = 0
    for path, rel in files:
        size = path.stat().st_size
        total += size
        if size > MAX_FILE:
            problems.append(f"{rel}: {size} bytes exceeds {MAX_FILE}")
        if path.suffix.lower() not in ALLOWED:
            problems.append(f"{rel}: extension {path.suffix!r} is not allowed")
        if any(part in {"__pycache__", ".git", ".venv", "node_modules"} for part in path.parts):
            problems.append(f"{rel}: cache or dependency directory is not allowed")
        try:
            raw = path.read_bytes()
            if raw.startswith(b"\xef\xbb\xbf"):
                problems.append(f"{rel}: UTF-8 BOM is not allowed")
            if b"\r" in raw:
                problems.append(f"{rel}: CR/CRLF line endings are not allowed")
            text = raw.decode("utf-8")
            for pattern in SECRET_PATTERNS:
                if pattern.search(text):
                    problems.append(f"{rel}: potential credential matched {pattern.pattern}")
        except UnicodeDecodeError:
            problems.append(f"{rel}: not valid UTF-8 text")
        mode = 0o755 if path.suffix.lower() in (".py", ".sh") else 0o644
        manifest.append({"path": rel, "bytes": size, "sha256": sha256(path), "zip_mode": f"{mode:04o}"})
    if total > MAX_TOTAL:
        problems.append(f"total {total} bytes exceeds {MAX_TOTAL}")
    github = root / "GITHUB_URL.txt"
    if require_github:
        if not github.is_file():
            problems.append("GITHUB_URL.txt is required")
        else:
            lines = github.read_text(encoding="utf-8").splitlines()
            if not lines or not re.fullmatch(r"https://github\.com/[^\s]+", lines[0]):
                problems.append("GITHUB_URL.txt first line must be a public HTTPS GitHub URL")
            if len(lines) > 2:
                problems.append("GITHUB_URL.txt has more than two lines")
            if len(lines) == 2 and not (root / lines[1]).exists():
                problems.append("GITHUB_URL.txt second line does not resolve inside the package")
    return problems, manifest


def build_zip(root: Path, destination: Path, manifest: list[dict[str, object]]) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for item in manifest:
            rel = str(item["path"])
            path = root / rel
            info = zipfile.ZipInfo(rel, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | int(str(item["zip_mode"]), 8)) << 16
            archive.writestr(info, path.read_bytes())
    with zipfile.ZipFile(destination) as archive:
        bad = archive.testzip()
        if bad:
            raise RuntimeError(f"ZIP CRC failure: {bad}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--require-github", action="store_true")
    parser.add_argument("--zip-out", type=Path)
    parser.add_argument("--manifest-out", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    problems, manifest = validate(root, args.require_github)
    report = {
        "root": str(root), "files": len(manifest), "bytes": sum(int(item["bytes"]) for item in manifest),
        "limits": {"files": MAX_FILES, "single_file_bytes": MAX_FILE, "total_bytes": MAX_TOTAL},
        "problems": problems, "manifest": manifest,
    }
    if args.manifest_out:
        args.manifest_out.parent.mkdir(parents=True, exist_ok=True)
        args.manifest_out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({key: value for key, value in report.items() if key != "manifest"}, ensure_ascii=False, indent=2))
    if problems:
        return 1
    if args.zip_out:
        build_zip(root, args.zip_out.resolve(), manifest)
        print(json.dumps({"zip": str(args.zip_out.resolve()), "bytes": args.zip_out.stat().st_size, "sha256": sha256(args.zip_out), "crc": "pass"}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
